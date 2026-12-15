"""Persistent SQLite storage for investigation cases, custom entity labels, and watchlists."""

from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
from uuid import uuid4

from evidence import valid_key
from wallet import wallet_history


BTC_ADDR_RE = re.compile(r"^(?:bc1[a-z0-9]{25,87}|[13][a-km-zA-HJ-NP-Z1-9]{25,34})$")
TRON_ADDR_RE = re.compile(r"^T[1-9A-HJ-NP-Za-km-z]{33}$")


DEFAULT_STORE = Path.home() / ".casebook" / "cases.sqlite3"
SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    graph_json TEXT NOT NULL DEFAULT '{"nodes":[],"edges":[],"memos":[]}',
    items_json TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS labels (
    address TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'custom',
    color TEXT NOT NULL DEFAULT '#38bdf8',
    note TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS watchlists (
    address TEXT PRIMARY KEY,
    label TEXT NOT NULL DEFAULT '',
    list_name TEXT NOT NULL DEFAULT 'Default',
    min_sol REAL NOT NULL DEFAULT 0,
    last_slot INTEGER,
    last_signature TEXT,
    last_checked_at TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS threads (
    id TEXT PRIMARY KEY,
    owner_wallet TEXT NOT NULL DEFAULT 'local',
    title TEXT NOT NULL,
    seed_json TEXT NOT NULL DEFAULT '{}',
    messages_json TEXT NOT NULL DEFAULT '[]',
    evidence_json TEXT NOT NULL DEFAULT '[]',
    graph_json TEXT NOT NULL DEFAULT '{"nodes":[],"edges":[],"memos":[]}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_threads_owner_updated ON threads(owner_wallet, updated_at DESC);
CREATE TABLE IF NOT EXISTS analyst_profiles (
    wallet TEXT PRIMARY KEY,
    display_name TEXT NOT NULL DEFAULT '',
    handle TEXT NOT NULL DEFAULT '',
    bio TEXT NOT NULL DEFAULT '',
    focus TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
"""


def _now():
    return datetime.now(timezone.utc).isoformat()


def _store_path(store=None):
    path = Path(store or os.environ.get("CASEBOOK_CASE_STORE") or DEFAULT_STORE).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _ensure_owner_columns(db):
    for table in ("cases", "labels", "watchlists"):
        cols = {row["name"] for row in db.execute(f"PRAGMA table_info({table})").fetchall()}
        if "owner_wallet" not in cols:
            db.execute(f"ALTER TABLE {table} ADD COLUMN owner_wallet TEXT NOT NULL DEFAULT 'local'")
    db.execute("CREATE INDEX IF NOT EXISTS idx_cases_owner_updated ON cases(owner_wallet, updated_at DESC)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_labels_owner_updated ON labels(owner_wallet, updated_at DESC)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_watchlists_owner ON watchlists(owner_wallet, list_name)")


def _connect(store=None):
    db = sqlite3.connect(_store_path(store), timeout=10)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    _ensure_owner_columns(db)
    return db


def _validate_address(address):
    if not isinstance(address, str):
        raise ValueError("Enter a valid Solana, EVM, Bitcoin, or Tron address.")
    addr = address.strip()
    if (valid_key(addr, 32)
            or (len(addr) == 42 and addr.startswith("0x") and all(c in "0123456789abcdefABCDEF" for c in addr[2:]))
            or BTC_ADDR_RE.fullmatch(addr)
            or TRON_ADDR_RE.fullmatch(addr)):
        return addr
    raise ValueError("Enter a valid Solana, EVM (0x), Bitcoin (bc1/1/3), or Tron (T...) address.")


# ---------------- Cases ----------------

def list_cases(*, owner_wallet="local", store=None):
    owner = _clean_owner(owner_wallet)
    with closing(_connect(store)) as db:
        rows = db.execute(
            "SELECT id, title, summary, status, created_at, updated_at, graph_json, items_json FROM cases WHERE owner_wallet = ? ORDER BY updated_at DESC",
            (owner,),
        ).fetchall()
    result = []
    for row in rows:
        graph = json.loads(row["graph_json"])
        items = json.loads(row["items_json"])
        result.append({
            "id": row["id"], "title": row["title"], "summary": row["summary"], "status": row["status"],
            "created_at": row["created_at"], "updated_at": row["updated_at"],
            "node_count": len(graph.get("nodes", [])), "edge_count": len(graph.get("edges", [])),
            "item_count": len(items),
        })
    return {"wallet": owner, "cases": result}


def get_case(case_id, *, owner_wallet="local", store=None):
    owner = _clean_owner(owner_wallet)
    with closing(_connect(store)) as db:
        row = db.execute("SELECT * FROM cases WHERE id = ? AND owner_wallet = ?", (case_id, owner)).fetchone()
    if row is None:
        raise LookupError("Case not found.")
    return {
        "id": row["id"], "title": row["title"], "summary": row["summary"], "status": row["status"],
        "created_at": row["created_at"], "updated_at": row["updated_at"],
        "graph": json.loads(row["graph_json"]), "items": json.loads(row["items_json"]),
    }


def save_case(payload, *, case_id=None, owner_wallet="local", store=None):
    if not isinstance(payload, dict):
        raise ValueError("Case payload must be a JSON object.")
    owner = _clean_owner(owner_wallet)
    title = str(payload.get("title") or "").strip()
    if not title or len(title) > 160:
        raise ValueError("Provide a case title between 1 and 160 characters.")
    summary = str(payload.get("summary") or "").strip()[:4000]
    status = str(payload.get("status") or "open").strip()
    if status not in ("open", "monitoring", "closed"):
        raise ValueError("Case status must be open, monitoring, or closed.")
    graph = payload.get("graph") if isinstance(payload.get("graph"), dict) else {"nodes": [], "edges": [], "memos": []}
    items = payload.get("items") if isinstance(payload.get("items"), list) else []
    now = _now()
    cid = case_id or str(payload.get("id") or f"case-{uuid4().hex[:10]}")
    with closing(_connect(store)) as db, db:
        existing = db.execute("SELECT created_at, owner_wallet FROM cases WHERE id = ?", (cid,)).fetchone()
        if existing and existing["owner_wallet"] != owner:
            cid = f"case-{uuid4().hex[:10]}"
            created = now
        else:
            created = existing["created_at"] if existing else now
        db.execute(
            """INSERT INTO cases(id, owner_wallet, title, summary, status, created_at, updated_at, graph_json, items_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
                 title=excluded.title, summary=excluded.summary, status=excluded.status,
                 updated_at=excluded.updated_at, graph_json=excluded.graph_json, items_json=excluded.items_json""",
            (cid, owner, title, summary, status, created, now,
             json.dumps(graph, ensure_ascii=True), json.dumps(items, ensure_ascii=True)),
        )
    return get_case(cid, owner_wallet=owner, store=store)


def delete_case(case_id, *, owner_wallet="local", store=None):
    owner = _clean_owner(owner_wallet)
    with closing(_connect(store)) as db, db:
        cur = db.execute("DELETE FROM cases WHERE id = ? AND owner_wallet = ?", (case_id, owner))
        if cur.rowcount == 0:
            raise LookupError("Case not found.")
    return {"deleted": case_id}


def pin_case_item(case_id, item, *, owner_wallet="local", store=None):
    owner = _clean_owner(owner_wallet)
    case = get_case(case_id, owner_wallet=owner, store=store)
    if not isinstance(item, dict) or not item.get("kind"):
        raise ValueError("Evidence item requires a kind.")
    digest = sha256(json.dumps(item, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    entry = {"id": f"ev-{uuid4().hex[:8]}", "pinned_at": _now(), "sha256": digest, **item}
    case["items"].append(entry)
    return save_case(case, case_id=case_id, owner_wallet=owner, store=store)


# ---------------- Custom Labels ----------------

def list_labels(*, owner_wallet="local", store=None):
    owner = _clean_owner(owner_wallet)
    with closing(_connect(store)) as db:
        rows = db.execute(
            "SELECT address, name, category, color, note, updated_at FROM labels WHERE owner_wallet = ? ORDER BY updated_at DESC",
            (owner,),
        ).fetchall()
    return {"wallet": owner, "labels": [{**dict(r), "origin": "user_label"} for r in rows]}


def upsert_label(address, name, *, category="custom", color="#38bdf8", note="", owner_wallet="local", store=None):
    owner = _clean_owner(owner_wallet)
    addr = _validate_address(address)
    clean_name = str(name or "").strip()
    if not clean_name or len(clean_name) > 80:
        raise ValueError("Provide a label name between 1 and 80 characters.")
    clean_cat = str(category or "custom").strip()[:32]
    clean_color = str(color or "#38bdf8").strip()
    if not clean_color.startswith("#") or len(clean_color) not in (4, 7):
        clean_color = "#38bdf8"
    clean_note = str(note or "").strip()[:1000]
    now = _now()
    with closing(_connect(store)) as db, db:
        db.execute(
            """INSERT INTO labels(address, owner_wallet, name, category, color, note, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(address) DO UPDATE SET
                 owner_wallet=excluded.owner_wallet, name=excluded.name, category=excluded.category, color=excluded.color,
                 note=excluded.note, updated_at=excluded.updated_at""",
            (addr, owner, clean_name, clean_cat, clean_color, clean_note, now),
        )
    return {"address": addr, "name": clean_name, "category": clean_cat, "color": clean_color,
            "note": clean_note, "updated_at": now, "origin": "user_label"}


def delete_label(address, *, owner_wallet="local", store=None):
    owner = _clean_owner(owner_wallet)
    addr = _validate_address(address)
    with closing(_connect(store)) as db, db:
        cur = db.execute("DELETE FROM labels WHERE address = ? AND owner_wallet = ?", (addr, owner))
        if cur.rowcount == 0:
            raise LookupError("Label not found.")
    return {"deleted": addr}


# ---------------- Watchlists ----------------

def list_watchlists(*, owner_wallet="local", store=None):
    owner = _clean_owner(owner_wallet)
    with closing(_connect(store)) as db:
        rows = db.execute(
            "SELECT * FROM watchlists WHERE owner_wallet = ? ORDER BY list_name, created_at DESC",
            (owner,),
        ).fetchall()
    return {"wallet": owner, "watchlists": [dict(r) for r in rows]}


def upsert_watch(address, *, label="", list_name="Default", min_sol=0.0, owner_wallet="local", store=None):
    owner = _clean_owner(owner_wallet)
    addr = address.strip() if isinstance(address, str) else ""
    if not valid_key(addr, 32):
        raise ValueError("Watchlists monitor 32-byte Solana addresses.")
    clean_label = str(label or "").strip()[:80]
    clean_list = str(list_name or "Default").strip()[:48] or "Default"
    try:
        threshold = max(0.0, float(min_sol))
    except (TypeError, ValueError):
        raise ValueError("Minimum SOL threshold must be a nonnegative number.") from None
    now = _now()
    with closing(_connect(store)) as db, db:
        db.execute(
            """INSERT INTO watchlists(address, owner_wallet, label, list_name, min_sol, created_at)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(address) DO UPDATE SET
                 owner_wallet=excluded.owner_wallet, label=excluded.label, list_name=excluded.list_name, min_sol=excluded.min_sol""",
            (addr, owner, clean_label, clean_list, threshold, now),
        )
        row = db.execute("SELECT * FROM watchlists WHERE address = ? AND owner_wallet = ?", (addr, owner)).fetchone()
    return dict(row)


def delete_watch(address, *, owner_wallet="local", store=None):
    owner = _clean_owner(owner_wallet)
    addr = address.strip() if isinstance(address, str) else ""
    if not valid_key(addr, 32):
        raise ValueError("Enter a valid Solana address.")
    with closing(_connect(store)) as db, db:
        cur = db.execute("DELETE FROM watchlists WHERE address = ? AND owner_wallet = ?", (addr, owner))
        if cur.rowcount == 0:
            raise LookupError("Watched address not found.")
    return {"deleted": addr}


def check_watchlist(*, address=None, owner_wallet="local", store=None, history_fn=None):
    """Poll finalized mentions for watched Solana addresses and return newly observed alerts."""
    owner = _clean_owner(owner_wallet)
    fetch = history_fn or wallet_history
    alerts = []
    now = _now()
    with closing(_connect(store)) as db:
        if address:
            rows = db.execute("SELECT * FROM watchlists WHERE address = ? AND owner_wallet = ?", (address, owner)).fetchall()
        else:
            rows = db.execute("SELECT * FROM watchlists WHERE owner_wallet = ? ORDER BY list_name, address LIMIT 12", (owner,)).fetchall()
        for row in rows:
            addr = row["address"]
            try:
                page = fetch(addr, until=row["last_signature"])
                events = page.get("events") or []
            except Exception as error:
                alerts.append({"address": addr, "label": row["label"], "status": "error", "error": str(error), "new_events": []})
                continue
            latest_sig = events[0]["signature"] if events else row["last_signature"]
            latest_slot = events[0]["slot"] if events else row["last_slot"]
            with db:
                db.execute(
                    "UPDATE watchlists SET last_slot=?, last_signature=?, last_checked_at=? WHERE address=?",
                    (latest_slot, latest_sig, now, addr),
                )
            alerts.append({
                "address": addr, "label": row["label"], "list_name": row["list_name"],
                "status": "checked", "checked_at": now, "latest_slot": latest_slot,
                "new_count": len(events), "new_events": events[:8],
            })
    return {"checked_at": now, "results": alerts}


# ---------------- Persistent Anadu Investigation Threads ----------------

def _clean_owner(owner_wallet):
    owner = str(owner_wallet or "local").strip()
    if not owner or owner == "local":
        return "local"
    if not valid_key(owner, 32):
        raise ValueError("Invalid owner wallet address.")
    return owner


def list_threads(*, owner_wallet="local", limit=50, store=None):
    owner = _clean_owner(owner_wallet)
    cap = max(1, min(int(limit or 50), 100))
    with closing(_connect(store)) as db:
        rows = db.execute(
            """SELECT id, owner_wallet, title, messages_json, evidence_json, graph_json, created_at, updated_at
               FROM threads WHERE owner_wallet = ? ORDER BY updated_at DESC LIMIT ?""",
            (owner, cap),
        ).fetchall()
    items = []
    for row in rows:
        try:
            msgs = json.loads(row["messages_json"] or "[]")
        except ValueError:
            msgs = []
        try:
            ev = json.loads(row["evidence_json"] or "[]")
        except ValueError:
            ev = []
        try:
            gr = json.loads(row["graph_json"] or "{}")
        except ValueError:
            gr = {}
        preview = ""
        for m in reversed(msgs):
            if isinstance(m, dict) and m.get("text"):
                preview = str(m["text"]).strip().replace("\n", " ")[:140]
                break
        items.append({
            "id": row["id"],
            "owner_wallet": row["owner_wallet"],
            "title": row["title"],
            "message_count": len(msgs),
            "evidence_count": len(ev),
            "node_count": len(gr.get("nodes") or []),
            "edge_count": len(gr.get("edges") or []),
            "preview": preview,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        })
    return {"wallet": owner, "threads": items}


def get_thread(thread_id, *, owner_wallet="local", store=None):
    owner = _clean_owner(owner_wallet)
    tid = str(thread_id or "").strip()
    if not tid or len(tid) > 80:
        raise ValueError("Invalid thread id.")
    with closing(_connect(store)) as db:
        row = db.execute("SELECT * FROM threads WHERE id = ? AND owner_wallet = ?", (tid, owner)).fetchone()
    if row is None:
        raise LookupError("Investigation thread not found.")
    return {
        "id": row["id"],
        "owner_wallet": row["owner_wallet"],
        "title": row["title"],
        "seed": json.loads(row["seed_json"] or "{}"),
        "messages": json.loads(row["messages_json"] or "[]"),
        "evidence": json.loads(row["evidence_json"] or "[]"),
        "graph": json.loads(row["graph_json"] or '{"nodes":[],"edges":[],"memos":[]}'),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def save_thread(payload, *, thread_id=None, owner_wallet="local", store=None):
    if not isinstance(payload, dict):
        raise ValueError("Thread payload must be a JSON object.")
    owner = _clean_owner(owner_wallet)
    messages = payload.get("messages") if isinstance(payload.get("messages"), list) else []
    evidence = payload.get("evidence") if isinstance(payload.get("evidence"), list) else []
    seed = payload.get("seed") if isinstance(payload.get("seed"), dict) else {}
    graph = payload.get("graph") if isinstance(payload.get("graph"), dict) else {"nodes": [], "edges": [], "memos": []}

    raw_title = str(payload.get("title") or "").strip()
    if not raw_title:
        first_user = next((m.get("text", "") for m in messages if isinstance(m, dict) and m.get("role") == "user" and m.get("text")), "")
        raw_title = str(first_user).strip().replace("\n", " ")[:96] or "Untitled investigation"
    title = raw_title[:160]

    # Bound stored messages/evidence reasonably while preserving full forensic fidelity
    bounded_msgs = messages[-60:]
    bounded_ev = evidence[-120:]

    now = _now()
    tid = str(thread_id or payload.get("id") or f"thr-{uuid4().hex[:12]}").strip()[:80]
    with closing(_connect(store)) as db, db:
        existing = db.execute("SELECT created_at, owner_wallet FROM threads WHERE id = ?", (tid,)).fetchone()
        if existing and existing["owner_wallet"] != owner:
            # Never overwrite another wallet's thread; allocate a fresh ID under this owner
            tid = f"thr-{uuid4().hex[:12]}"
            created = now
        else:
            created = existing["created_at"] if existing else now
        db.execute(
            """INSERT INTO threads(id, owner_wallet, title, seed_json, messages_json, evidence_json, graph_json, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
                 title=excluded.title, seed_json=excluded.seed_json, messages_json=excluded.messages_json,
                 evidence_json=excluded.evidence_json, graph_json=excluded.graph_json, updated_at=excluded.updated_at""",
            (
                tid, owner, title,
                json.dumps(seed, ensure_ascii=True),
                json.dumps(bounded_msgs, ensure_ascii=True),
                json.dumps(bounded_ev, ensure_ascii=True),
                json.dumps(graph, ensure_ascii=True),
                created, now,
            ),
        )
    return get_thread(tid, owner_wallet=owner, store=store)


def delete_thread(thread_id, *, owner_wallet="local", store=None):
    owner = _clean_owner(owner_wallet)
    tid = str(thread_id or "").strip()
    if not tid:
        raise ValueError("Invalid thread id.")
    with closing(_connect(store)) as db, db:
        cur = db.execute("DELETE FROM threads WHERE id = ? AND owner_wallet = ?", (tid, owner))
        if cur.rowcount == 0:
            raise LookupError("Investigation thread not found.")
    return {"deleted": tid, "wallet": owner}


def claim_local_threads(owner_wallet, *, thread_ids=None, store=None):
    owner = _clean_owner(owner_wallet)
    if owner == "local":
        raise ValueError("Connect a Solana wallet to claim local threads.")
    with closing(_connect(store)) as db, db:
        if isinstance(thread_ids, list) and thread_ids:
            clean_ids = [str(t).strip() for t in thread_ids if str(t).strip()][:50]
            if not clean_ids:
                return {"wallet": owner, "claimed": 0}
            placeholders = ",".join("?" for _ in clean_ids)
            cur = db.execute(
                f"UPDATE threads SET owner_wallet = ? WHERE owner_wallet = 'local' AND id IN ({placeholders})",
                [owner, *clean_ids],
            )
        else:
            cur = db.execute("UPDATE threads SET owner_wallet = ? WHERE owner_wallet = 'local'", (owner,))
    return {"wallet": owner, "claimed": cur.rowcount}


def claim_local_workspace(owner_wallet, *, store=None):
    """Migrate unsaved 'local' threads, cases, labels, and watchlists into a signed-in Solana wallet."""
    owner = _clean_owner(owner_wallet)
    if owner == "local":
        raise ValueError("Connect a Solana wallet to claim local workspace data.")
    counts = {}
    with closing(_connect(store)) as db, db:
        for table in ("threads", "cases", "labels", "watchlists"):
            cur = db.execute(f"UPDATE {table} SET owner_wallet = ? WHERE owner_wallet = 'local'", (owner,))
            counts[table] = cur.rowcount
    return {"wallet": owner, "claimed": counts}


def get_workspace_summary(*, owner_wallet="local", store=None):
    """Return the analyst's complete wallet-scoped dashboard overview."""
    owner = _clean_owner(owner_wallet)
    threads = list_threads(owner_wallet=owner, limit=12, store=store)["threads"]
    cases = list_cases(owner_wallet=owner, store=store)["cases"]
    labels = list_labels(owner_wallet=owner, store=store)["labels"]
    watchlists = list_watchlists(owner_wallet=owner, store=store)["watchlists"]
    return {
        "wallet": owner,
        "authenticated": owner != "local",
        "counts": {
            "threads": len(threads),
            "cases": len(cases),
            "labels": len(labels),
            "watchlists": len(watchlists),
        },
        "recent_threads": threads[:8],
        "recent_cases": cases[:8],
        "labels": labels[:12],
        "watchlists": watchlists[:12],
    }


def upsert_profile(payload, *, owner_wallet="local", store=None):
    """Create or update the analyst profile metadata scoped to a Solana wallet (or local workspace)."""
    if not isinstance(payload, dict):
        raise ValueError("Profile payload must be a JSON object.")
    owner = _clean_owner(owner_wallet)
    display_name = str(payload.get("display_name") or "").strip()[:64]
    raw_handle = str(payload.get("handle") or "").strip().lstrip("@")
    handle = re.sub(r"[^A-Za-z0-9_.-]", "", raw_handle)[:32]
    bio = str(payload.get("bio") or "").strip()[:280]
    focus = str(payload.get("focus") or "").strip()[:80]
    now = _now()
    with closing(_connect(store)) as db, db:
        db.execute(
            """INSERT INTO analyst_profiles(wallet, display_name, handle, bio, focus, updated_at)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(wallet) DO UPDATE SET
                 display_name=excluded.display_name, handle=excluded.handle,
                 bio=excluded.bio, focus=excluded.focus, updated_at=excluded.updated_at""",
            (owner, display_name, handle, bio, focus, now),
        )
    return get_profile(owner_wallet=owner, store=store)


def get_profile(*, owner_wallet="local", store=None):
    """Return the analyst's profile metadata, stats, and merged past activity timeline."""
    owner = _clean_owner(owner_wallet)
    with closing(_connect(store)) as db:
        row = db.execute("SELECT * FROM analyst_profiles WHERE wallet = ?", (owner,)).fetchone()
        bundles = []
        tbl = db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='published_bundles'").fetchone()
        if tbl:
            b_rows = db.execute(
                """SELECT id, title, summary, category, bundle_sha256, receipt_count, proof_count, signed, created_at
                   FROM published_bundles WHERE owner_wallet = ? OR author_wallet = ?
                   ORDER BY created_at DESC LIMIT 40""",
                (owner, owner),
            ).fetchall()
            bundles = [
                {
                    "bundle_id": r["id"],
                    "title": r["title"],
                    "summary": r["summary"],
                    "category": r["category"],
                    "bundle_sha256": r["bundle_sha256"],
                    "receipt_count": int(r["receipt_count"] or 0),
                    "proof_count": int(r["proof_count"] or 0),
                    "signed": bool(r["signed"]),
                    "created_at": r["created_at"],
                }
                for r in b_rows
            ]

    profile = {
        "display_name": row["display_name"] if row else "",
        "handle": row["handle"] if row else "",
        "bio": row["bio"] if row else "",
        "focus": row["focus"] if row else "",
        "updated_at": row["updated_at"] if row else None,
    }
    threads = list_threads(owner_wallet=owner, limit=50, store=store)["threads"]
    cases = list_cases(owner_wallet=owner, store=store)["cases"]
    labels = list_labels(owner_wallet=owner, store=store)["labels"]
    watchlists = list_watchlists(owner_wallet=owner, store=store)["watchlists"]

    activity = []
    for t in threads:
        activity.append({
            "kind": "thread",
            "id": t["id"],
            "title": t["title"],
            "subtitle": f"{t['message_count']} msgs · {t['evidence_count']} receipts · {t['node_count']} nodes",
            "timestamp": t["updated_at"] or t["created_at"] or "",
            "badge": "Anadu Thread",
        })
    for b in bundles:
        activity.append({
            "kind": "bundle",
            "id": b["bundle_id"],
            "title": b["title"],
            "subtitle": f"{b['receipt_count']} receipts · {b['proof_count']} Lean 4 · sha256:{b['bundle_sha256'][:10]}…",
            "timestamp": b["created_at"] or "",
            "badge": "Ed25519 Signed" if b["signed"] else "Proof Bundle",
            "signed": b["signed"],
        })
    for c in cases:
        activity.append({
            "kind": "case",
            "id": c["id"],
            "title": c["title"],
            "subtitle": f"{c['node_count']} nodes · {c['edge_count']} edges · {c['item_count']} evidence items",
            "timestamp": c["updated_at"] or c["created_at"] or "",
            "badge": "Saved Canvas",
        })
    for lb in labels:
        activity.append({
            "kind": "label",
            "id": lb["address"],
            "title": lb["name"],
            "subtitle": f"{lb['address'][:10]}… · {lb['category']}" + (f" · {lb['note']}" if lb.get("note") else ""),
            "timestamp": lb.get("updated_at") or "",
            "badge": "Entity Label",
        })
    for w in watchlists:
        activity.append({
            "kind": "watchlist",
            "id": w["address"],
            "title": w["label"] or w["address"][:12] + "…",
            "subtitle": f"{w['address'][:10]}… · List: {w['list_name']}",
            "timestamp": w.get("last_checked_at") or w.get("created_at") or "",
            "badge": "Watchlist",
        })
    activity.sort(key=lambda item: item.get("timestamp") or "", reverse=True)

    return {
        "wallet": owner,
        "authenticated": owner != "local",
        "profile": profile,
        "counts": {
            "threads": len(threads),
            "cases": len(cases),
            "bundles": len(bundles),
            "signed_bundles": sum(1 for b in bundles if b["signed"]),
            "labels": len(labels),
            "watchlists": len(watchlists),
            "total_messages": sum(int(t.get("message_count") or 0) for t in threads),
            "total_evidence": sum(int(t.get("evidence_count") or 0) for t in threads),
        },
        "activity": activity[:80],
        "threads": threads,
        "bundles": bundles,
        "cases": cases,
        "labels": labels,
        "watchlists": watchlists,
    }
