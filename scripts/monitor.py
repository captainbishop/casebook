"""Persistent multi-chain breakout monitor & background alert daemon (Solana wallets/programs + EVM wallets).

Catches dormant post-exploit breakouts (e.g. ETH balance drops or nonce jumps), Solana wallet activity,
and executable program upgrades/authority transfers, with deduplicated SQLite alert history and optional webhooks.
"""

import argparse
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import ipaddress
import json
import socket
import threading
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4

from cases import _connect, _now
from evidence import valid_key
from multichain import EVM_ADDR_RE, EVM_CHAINS, _evm_rpc
from programs import inspect_program
from wallet import wallet_history


MONITOR_SCHEMA = """
CREATE TABLE IF NOT EXISTS monitors (
    id TEXT PRIMARY KEY,
    chain TEXT NOT NULL,
    address TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'wallet',
    label TEXT NOT NULL DEFAULT '',
    min_delta REAL NOT NULL DEFAULT 0,
    webhook_url TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    last_cursor TEXT,
    last_balance_atomic TEXT,
    last_nonce INTEGER,
    last_deployment_slot INTEGER,
    last_authority TEXT,
    last_checked_at TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(chain, address, kind)
);
CREATE TABLE IF NOT EXISTS monitor_alerts (
    id TEXT PRIMARY KEY,
    monitor_id TEXT NOT NULL,
    chain TEXT NOT NULL,
    address TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    severity TEXT NOT NULL DEFAULT 'medium',
    alert_type TEXT NOT NULL,
    summary TEXT NOT NULL,
    delta_native REAL,
    tx_hash TEXT NOT NULL DEFAULT '',
    detected_at TEXT NOT NULL,
    webhook_status TEXT NOT NULL DEFAULT 'none'
);
"""


def _connect_monitors(store=None):
    db = _connect(store)
    db.executescript(MONITOR_SCHEMA)
    return db


def _validate_webhook(url):
    clean = str(url or "").strip()
    if not clean:
        return ""
    parsed = urlsplit(clean)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError("Webhook URL must be a public https:// endpoint.")
    try:
        for info in socket.getaddrinfo(parsed.hostname or "", None):
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast:
                raise ValueError("Webhook URL cannot target a private or loopback IP.")
    except OSError:
        pass
    return clean


def _post_webhook(url, alert, *, send_fn=None):
    if not url:
        return "none"
    payload = {
        "content": f"[Casebook Alert · {alert['severity'].upper()}] {alert['label'] or alert['address']} ({alert['chain']}): {alert['summary']}",
        "alert": alert,
    }
    try:
        if send_fn is not None:
            send_fn(url, payload)
        else:
            req = Request(url, data=json.dumps(payload).encode("utf-8"),
                          headers={"Content-Type": "application/json", "User-Agent": "Casebook/0.1"})
            with urlopen(req, timeout=8) as resp:
                resp.read(256)
        return "delivered"
    except Exception as err:
        return f"failed:{str(err)[:80]}"


def list_monitors(*, store=None):
    with closing(_connect_monitors(store)) as db:
        rows = db.execute("SELECT * FROM monitors ORDER BY created_at DESC").fetchall()
    return {"monitors": [dict(r) for r in rows]}


def list_alerts(*, limit=50, store=None):
    with closing(_connect_monitors(store)) as db:
        rows = db.execute(
            "SELECT * FROM monitor_alerts ORDER BY detected_at DESC LIMIT ?",
            (min(max(int(limit), 1), 200),),
        ).fetchall()
    return {"alerts": [dict(r) for r in rows]}


def upsert_monitor(address, *, chain="solana", kind="wallet", label="", min_delta=0.0,
                   webhook_url="", enabled=True, store=None):
    clean_chain = str(chain or "solana").strip().lower()
    clean_kind = str(kind or "wallet").strip().lower()
    addr = str(address or "").strip()
    if clean_chain == "solana":
        if not valid_key(addr, 32):
            raise ValueError("Enter a valid 32-byte Solana address or program ID.")
        if clean_kind not in ("wallet", "program"):
            raise ValueError("Solana monitor kind must be wallet or program.")
    elif clean_chain in EVM_CHAINS:
        if not EVM_ADDR_RE.fullmatch(addr):
            raise ValueError("Enter a valid 0x EVM address.")
        clean_kind = "wallet"
    else:
        raise ValueError("Monitor chain must be solana, ethereum, arbitrum, or base.")

    threshold = max(0.0, float(min_delta or 0.0))
    hook = _validate_webhook(webhook_url)
    clean_label = str(label or "").strip()[:80]
    now = _now()
    mid = f"mon-{sha256(f'{clean_chain}:{clean_kind}:{addr}'.encode()).hexdigest()[:10]}"
    with closing(_connect_monitors(store)) as db, db:
        db.execute(
            """INSERT INTO monitors(id, chain, address, kind, label, min_delta, webhook_url, enabled, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(chain, address, kind) DO UPDATE SET
                 label=excluded.label, min_delta=excluded.min_delta,
                 webhook_url=excluded.webhook_url, enabled=excluded.enabled""",
            (mid, clean_chain, addr, clean_kind, clean_label, threshold, hook, 1 if enabled else 0, now),
        )
        row = db.execute("SELECT * FROM monitors WHERE chain=? AND address=? AND kind=?",
                         (clean_chain, addr, clean_kind)).fetchone()
    return dict(row)


def delete_monitor(monitor_id, *, store=None):
    with closing(_connect_monitors(store)) as db, db:
        cur = db.execute("DELETE FROM monitors WHERE id = ?", (monitor_id,))
        if cur.rowcount == 0:
            raise LookupError("Monitor not found.")
    return {"deleted": monitor_id}


def poll_monitors(*, monitor_id=None, store=None, history_fn=None, program_fn=None, evm_rpc_fn=None, webhook_fn=None):
    """Run one live check cycle across active Solana/EVM monitors, emitting deduplicated breakout/upgrade alerts."""
    hist = history_fn or wallet_history
    prog_check = program_fn or (lambda p: inspect_program(p, source_lookup=None))
    now = _now()
    new_alerts = []
    checked = []

    with closing(_connect_monitors(store)) as db:
        if monitor_id:
            rows = db.execute("SELECT * FROM monitors WHERE id = ?", (monitor_id,)).fetchall()
        else:
            rows = db.execute("SELECT * FROM monitors WHERE enabled = 1 ORDER BY created_at DESC LIMIT 20").fetchall()

        for row in rows:
            m = dict(row)
            mid, chain, addr, kind = m["id"], m["chain"], m["address"], m["kind"]
            threshold = float(m["min_delta"] or 0.0)
            emitted = []

            def record_alert(alert_type, severity, summary, *, delta_native=None, tx_hash=""):
                dedup_key = sha256(f"{mid}:{alert_type}:{tx_hash}:{summary}".encode()).hexdigest()[:12]
                aid = f"alrt-{dedup_key}"
                exists = db.execute("SELECT 1 FROM monitor_alerts WHERE id = ?", (aid,)).fetchone()
                if exists:
                    return
                alert = {
                    "id": aid, "monitor_id": mid, "chain": chain, "address": addr,
                    "label": m["label"], "severity": severity, "alert_type": alert_type,
                    "summary": summary, "delta_native": delta_native, "tx_hash": tx_hash,
                    "detected_at": now,
                }
                alert["webhook_status"] = _post_webhook(m["webhook_url"], alert, send_fn=webhook_fn)
                with db:
                    db.execute(
                        """INSERT INTO monitor_alerts(id, monitor_id, chain, address, label, severity, alert_type,
                           summary, delta_native, tx_hash, detected_at, webhook_status)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (alert["id"], mid, chain, addr, alert["label"], severity, alert_type,
                         summary, delta_native, tx_hash, now, alert["webhook_status"]),
                    )
                emitted.append(alert)
                new_alerts.append(alert)

            try:
                if chain == "solana" and kind == "wallet":
                    page = hist(addr, until=m["last_cursor"])
                    events = page.get("events") or []
                    latest_sig = events[0]["signature"] if events else m["last_cursor"]
                    if m["last_cursor"] is not None and events:
                        for ev in events[:5]:
                            sol_moved = sum(
                                int(tr.get("atomic") or 0) / 1e9
                                for tr in (ev.get("transfers") or [])
                                if tr.get("asset") == "SOL"
                            )
                            if sol_moved >= threshold:
                                record_alert(
                                    "sol_activity", "high" if sol_moved >= max(10.0, threshold) else "medium",
                                    f"New finalized Solana tx at slot {ev.get('slot')} moving {sol_moved:,.4f} SOL.",
                                    delta_native=round(sol_moved, 6), tx_hash=ev.get("signature") or "",
                                )
                    with db:
                        db.execute("UPDATE monitors SET last_cursor=?, last_checked_at=? WHERE id=?", (latest_sig, now, mid))

                elif chain == "solana" and kind == "program":
                    prof = prog_check(addr)
                    dep = prof.get("deployment") or {}
                    dep_slot = dep.get("slot")
                    auth = dep.get("upgrade_authority") or ""
                    if m["last_deployment_slot"] is not None and dep_slot != m["last_deployment_slot"]:
                        record_alert(
                            "program_upgrade", "high",
                            f"Program deployment slot changed {m['last_deployment_slot']} -> {dep_slot}.",
                            tx_hash=str(dep_slot),
                        )
                    if m["last_authority"] is not None and auth != m["last_authority"]:
                        record_alert(
                            "authority_change", "high",
                            f"Program upgrade authority changed {m['last_authority'] or 'immutable'} -> {auth or 'immutable'}.",
                            tx_hash=auth,
                        )
                    with db:
                        db.execute(
                            "UPDATE monitors SET last_deployment_slot=?, last_authority=?, last_checked_at=? WHERE id=?",
                            (dep_slot, auth, now, mid),
                        )

                elif chain in EVM_CHAINS:
                    bal_wei = int(_evm_rpc(chain, "eth_getBalance", [addr, "finalized"], rpc_fn=evm_rpc_fn), 16)
                    nonce = int(_evm_rpc(chain, "eth_getTransactionCount", [addr, "finalized"], rpc_fn=evm_rpc_fn), 16)
                    if m["last_balance_atomic"] is not None:
                        prev_wei = int(m["last_balance_atomic"])
                        delta_eth = (bal_wei - prev_wei) / 1e18
                        if abs(delta_eth) >= max(threshold, 1e-6):
                            direction = "inflow" if delta_eth > 0 else "BREAKOUT OUTFLOW"
                            record_alert(
                                "evm_balance_breakout", "high" if delta_eth < 0 else "medium",
                                f"{chain.upper()} {direction}: {delta_eth:+,.4f} ETH (new balance {bal_wei / 1e18:,.4f} ETH, nonce {nonce}).",
                                delta_native=round(delta_eth, 6), tx_hash=f"nonce:{nonce}",
                            )
                    if m["last_nonce"] is not None and nonce > int(m["last_nonce"]):
                        record_alert(
                            "evm_nonce_jump", "high",
                            f"{chain.upper()} outgoing nonce advanced {m['last_nonce']} -> {nonce} (dormant wallet active!).",
                            tx_hash=f"nonce:{nonce}",
                        )
                    with db:
                        db.execute(
                            "UPDATE monitors SET last_balance_atomic=?, last_nonce=?, last_checked_at=? WHERE id=?",
                            (str(bal_wei), nonce, now, mid),
                        )
                checked.append({"id": mid, "chain": chain, "address": addr, "status": "ok", "alerts_emitted": len(emitted)})
            except Exception as err:
                checked.append({"id": mid, "chain": chain, "address": addr, "status": "error", "error": str(err)})

    return {"checked_at": now, "monitors_checked": len(checked), "new_alerts_count": len(new_alerts),
            "results": checked, "new_alerts": new_alerts}


class MonitorDaemon:
    """Optional background polling thread for serve.py (idle when stopped or no monitors enabled)."""

    def __init__(self, interval_seconds=60):
        self.interval = max(15, int(interval_seconds))
        self._stop = threading.Event()
        self._thread = None
        self.last_run = None
        self.last_summary = None

    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def start(self, interval_seconds=None):
        if interval_seconds is not None:
            self.interval = max(15, int(interval_seconds))
        if self.running():
            return self.status()
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="casebook-monitor-daemon")
        self._thread.start()
        return self.status()

    def stop(self):
        self._stop.set()
        return self.status()

    def _loop(self):
        while not self._stop.is_set():
            try:
                res = poll_monitors()
                self.last_run = res["checked_at"]
                self.last_summary = {
                    "monitors_checked": res["monitors_checked"],
                    "new_alerts_count": res["new_alerts_count"],
                }
            except Exception as err:
                self.last_summary = {"error": str(err)}
            self._stop.wait(self.interval)

    def status(self):
        return {"running": self.running(), "interval_seconds": self.interval,
                "last_run": self.last_run, "last_summary": self.last_summary}


DAEMON = MonitorDaemon()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    sub.add_parser("alerts")
    sub.add_parser("poll")
    p_add = sub.add_parser("add")
    p_add.add_argument("address")
    p_add.add_argument("--chain", default="solana")
    p_add.add_argument("--kind", default="wallet")
    p_add.add_argument("--label", default="")
    p_add.add_argument("--min-delta", type=float, default=0.0)
    args = parser.parse_args()
    try:
        if args.cmd == "list":
            print(json.dumps(list_monitors(), indent=2))
        elif args.cmd == "alerts":
            print(json.dumps(list_alerts(), indent=2))
        elif args.cmd == "poll":
            print(json.dumps(poll_monitors(), indent=2))
        else:
            print(json.dumps(upsert_monitor(args.address, chain=args.chain, kind=args.kind,
                                            label=args.label, min_delta=args.min_delta), indent=2))
    except (OSError, ValueError, RuntimeError) as err:
        parser.exit(1, f"{err}\n")
