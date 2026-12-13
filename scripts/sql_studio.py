"""Read-only forensic SQL Studio (local Casebook SQLite + Hylo/Replay views) and optional Dune Analytics API connector."""

import argparse
from contextlib import closing
from datetime import datetime, timezone
import gzip
import json
import os
from pathlib import Path
import re
import sqlite3
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from evidence import ROOT


FORBIDDEN_SQL = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|ATTACH|DETACH|PRAGMA|REPLACE|VACUUM|REINDEX|TRIGGER)\b",
    re.IGNORECASE,
)

HYLO_MAP_CANDIDATES = (
    ROOT / "model" / "cases" / "hylo-exploit.json",
    ROOT.parent.parent / "work" / "solana-casebook" / "hylo-full-map.json",
)

PRESET_QUERIES = [
    {
        "id": "wallet-top-counterparties",
        "title": "Indexed Wallets · Top Counterparties",
        "description": "Query live ~/.casebook/wallets.sqlite3 transfers grouped by wallet, counterparty, asset, and direction.",
        "sql": (
            "SELECT wallet, counterparty, direction, asset, COUNT(*) AS transfer_count, "
            "MIN(slot) AS first_slot, MAX(slot) AS last_slot "
            "FROM wallet_transfers GROUP BY wallet, counterparty, direction, asset "
            "ORDER BY transfer_count DESC LIMIT 30"
        ),
    },
    {
        "id": "spot-wash-screen",
        "title": "Market Replay · Two-Sided Sender Screen",
        "description": "Identify captured Spot senders trading on both buy (+1) and sell (-1) sides within the replay capture.",
        "sql": (
            "SELECT actor, COUNT(*) AS fills, "
            "ROUND(SUM(CASE WHEN direction = 1 THEN usd ELSE 0 END), 2) AS buy_usd, "
            "ROUND(SUM(CASE WHEN direction = -1 THEN usd ELSE 0 END), 2) AS sell_usd, "
            "ROUND(SUM(usd), 2) AS gross_turnover_usd "
            "FROM market_fills WHERE market = 'Spot' "
            "GROUP BY actor HAVING buy_usd > 0 AND sell_usd > 0 "
            "ORDER BY gross_turnover_usd DESC LIMIT 20"
        ),
    },
    {
        "id": "saved-cases",
        "title": "Saved Cases & Status",
        "description": "List saved investigation cases in ~/.casebook/cases.sqlite3.",
        "sql": "SELECT id, title, status, updated_at FROM cb_cases ORDER BY updated_at DESC LIMIT 25",
    },
    {
        "id": "custom-labels",
        "title": "Private Entity Labels",
        "description": "List private multi-chain labels stored in cases.sqlite3.",
        "sql": "SELECT address, name, category, note, updated_at FROM cb_labels ORDER BY updated_at DESC LIMIT 50",
    },
    {
        "id": "program-upgrades",
        "title": "Observed Program Deployments",
        "description": "Review historical Solana program deployment snapshots recorded in ~/.casebook/programs.sqlite3.",
        "sql": "SELECT program, deployment_slot, upgrade_authority, executable_sha256, observed_at FROM cb_programs ORDER BY observed_at DESC LIMIT 25",
    },
]


def _load_hylo_rows():
    for candidate in HYLO_MAP_CANDIDATES:
        if not candidate.is_file():
            continue
        data = json.loads(candidate.read_text(encoding="utf-8"))
        # Support either hylo-full-map.json or normalized hylo-exploit.json
        if "events" in data and isinstance(data["events"], list):
            return data["events"]
        if "phases" in data and isinstance(data["phases"], dict):
            rows = []
            attacker = data.get("attacker", "")
            for phase, evs in data["phases"].items():
                for ev in evs:
                    progs = ev.get("programs") or []
                    non_sys = [p for p in progs if p not in (
                        "11111111111111111111111111111111", "ComputeBudget111111111111111111111111111111",
                        "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL", "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
                    )]
                    sol_sum = 0.0
                    dest = ""
                    for x in ev.get("transfers") or []:
                        if x.get("asset") == "SOL" and (not attacker or x.get("source") == attacker):
                            sol_sum += int(x.get("atomic") or 0) / 1e9
                            if not dest:
                                dest = x.get("destination") or ""
                    rows.append({
                        "signature": ev.get("signature"), "slot": ev.get("slot") or 0,
                        "time": ev.get("time") or 0, "phase": phase,
                        "success": 1 if ev.get("success") else 0,
                        "primary_program": non_sys[0] if non_sys else (progs[0] if progs else ""),
                        "destination": dest, "sol_amount": sol_sum,
                        "transfer_count": len(ev.get("transfers") or []),
                    })
            return rows
    return []


def _build_analytics_db(*, cases_store=None, programs_store=None, wallets_store=None):
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE hylo_events (
            signature TEXT, slot INTEGER, time INTEGER, phase TEXT,
            success INTEGER, primary_program TEXT, destination TEXT,
            sol_amount REAL, transfer_count INTEGER
        );
        CREATE TABLE market_fills (
            id TEXT, market TEXT, tape TEXT, instrument TEXT, time INTEGER,
            slot INTEGER, actor TEXT, direction INTEGER, usd REAL, signature TEXT
        );
        CREATE TABLE wallet_transfers (
            wallet TEXT, signature TEXT, path TEXT, slot INTEGER,
            counterparty TEXT, direction TEXT, asset TEXT, amount TEXT
        );
        CREATE TABLE wallet_events (
            wallet TEXT, signature TEXT, slot INTEGER, state TEXT
        );
        CREATE TABLE cb_cases (
            id TEXT, title TEXT, summary TEXT, status TEXT, created_at TEXT, updated_at TEXT
        );
        CREATE TABLE cb_labels (
            address TEXT, name TEXT, category TEXT, color TEXT, note TEXT, updated_at TEXT
        );
        CREATE TABLE cb_watchlists (
            address TEXT, label TEXT, list_name TEXT, min_sol REAL, last_slot INTEGER, last_checked_at TEXT
        );
        CREATE TABLE cb_programs (
            program TEXT, deployment_slot INTEGER, upgrade_authority TEXT,
            executable_sha256 TEXT, observed_at TEXT
        );
    """)

    hylo_rows = _load_hylo_rows()
    if hylo_rows:
        db.executemany(
            "INSERT INTO hylo_events VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(r.get("signature"), r.get("slot"), r.get("time"), r.get("phase"),
              r.get("success"), r.get("primary_program"), r.get("destination"),
              r.get("sol_amount", 0.0), r.get("transfer_count", 0)) for r in hylo_rows],
        )

    fills_path = ROOT / "model" / "fills.json.gz"
    if fills_path.is_file():
        try:
            with gzip.open(fills_path, "rt", encoding="utf-8") as stream:
                cap = json.load(stream)
            fill_tuples = []
            for tape in cap.get("tapes") or []:
                mkt = tape.get("market") or ""
                tid = tape.get("id") or ""
                for f in (tape.get("records") or tape.get("fills") or []):
                    fill_tuples.append((
                        f.get("id"), mkt, tid, f.get("instrument"), f.get("time"),
                        f.get("slot"), f.get("actor"), f.get("direction"), f.get("usd"), f.get("signature"),
                    ))
            if fill_tuples:
                db.executemany("INSERT INTO market_fills VALUES (?,?,?,?,?,?,?,?,?,?)", fill_tuples)
        except Exception:
            pass

    c_path = Path(cases_store or os.environ.get("CASEBOOK_CASE_STORE") or (Path.home() / ".casebook" / "cases.sqlite3")).expanduser()
    if c_path.is_file():
        try:
            with closing(sqlite3.connect(f"file:{c_path}?mode=ro", uri=True)) as src:
                for row in src.execute("SELECT id, title, summary, status, created_at, updated_at FROM cases"):
                    db.execute("INSERT INTO cb_cases VALUES (?,?,?,?,?,?)", row)
                for row in src.execute("SELECT address, name, category, color, note, updated_at FROM labels"):
                    db.execute("INSERT INTO cb_labels VALUES (?,?,?,?,?,?)", row)
                for row in src.execute("SELECT address, label, list_name, min_sol, last_slot, last_checked_at FROM watchlists"):
                    db.execute("INSERT INTO cb_watchlists VALUES (?,?,?,?,?,?)", row)
        except sqlite3.Error:
            pass

    p_path = Path(programs_store or os.environ.get("CASEBOOK_PROGRAM_STORE") or (Path.home() / ".casebook" / "programs.sqlite3")).expanduser()
    if p_path.is_file():
        try:
            with closing(sqlite3.connect(f"file:{p_path}?mode=ro", uri=True)) as src:
                cols = {r[1] for r in src.execute("PRAGMA table_info(observations)")}
                if {"program", "deployment_json", "observed_at"} <= cols:
                    for prog, dep_json, obs_at in src.execute("SELECT program, deployment_json, observed_at FROM observations LIMIT 500"):
                        dep = json.loads(dep_json) if dep_json else {}
                        db.execute(
                            "INSERT INTO cb_programs VALUES (?,?,?,?,?)",
                            (prog, dep.get("slot"), dep.get("upgrade_authority"), dep.get("executable_sha256"), obs_at),
                        )
        except sqlite3.Error:
            pass

    w_path = Path(wallets_store or os.environ.get("CASEBOOK_WALLET_STORE") or (Path.home() / ".casebook" / "wallets.sqlite3")).expanduser()
    if w_path.is_file():
        try:
            with closing(sqlite3.connect(f"file:{w_path}?mode=ro", uri=True)) as src:
                for row in src.execute("SELECT wallet, signature, path, slot, counterparty, direction, asset, amount FROM transfers LIMIT 5000"):
                    db.execute("INSERT INTO wallet_transfers VALUES (?,?,?,?,?,?,?,?)", row)
                for row in src.execute("SELECT wallet, signature, slot, state FROM events LIMIT 5000"):
                    db.execute("INSERT INTO wallet_events VALUES (?,?,?,?)", row)
        except sqlite3.Error:
            pass

    return db


def run_local_sql(sql, *, limit=200, cases_store=None, programs_store=None, wallets_store=None):
    """Execute a read-only SELECT/WITH SQL query over Casebook's forensic tables."""
    query = str(sql or "").strip().rstrip(";").strip()
    if not query or len(query) > 8000:
        raise ValueError("Provide a SELECT or WITH SQL query up to 8,000 characters.")
    if not re.match(r"^(SELECT|WITH|EXPLAIN)\b", query, re.IGNORECASE):
        raise ValueError("Only read-only SELECT, WITH, or EXPLAIN queries are permitted.")
    if ";" in query or FORBIDDEN_SQL.search(query):
        raise ValueError("Multi-statement or write SQL operations are blocked.")

    row_cap = min(max(int(limit), 1), 500)
    with closing(_build_analytics_db(cases_store=cases_store, programs_store=programs_store, wallets_store=wallets_store)) as db:
        cur = db.execute(query)
        columns = [desc[0] for desc in (cur.description or [])]
        raw_rows = cur.fetchmany(row_cap + 1)
        truncated = len(raw_rows) > row_cap
        rows = [dict(zip(columns, r)) for r in raw_rows[:row_cap]]

    return {
        "engine": "Casebook Forensic SQL (SQLite RO)",
        "executed_at": datetime.now(timezone.utc).isoformat(),
        "sql": query,
        "columns": columns,
        "row_count": len(rows),
        "truncated": truncated,
        "rows": rows,
        "tables": ["wallet_transfers", "wallet_events", "hylo_events", "market_fills", "cb_cases", "cb_labels", "cb_watchlists", "cb_programs"],
    }


def query_dune(query_id, *, limit=100, fetch_fn=None):
    """Fetch cached Dune Analytics results when DUNE_API_KEY is configured, or return honest status + direct links."""
    qid_str = str(query_id or "").strip()
    if not qid_str.isdigit():
        raise ValueError("Enter a numeric Dune query ID (e.g. 3419983).")
    qid = int(qid_str)
    page_url = f"https://dune.com/queries/{qid}"
    api_url = f"https://api.dune.com/api/v1/query/{qid}/results?limit={min(max(int(limit), 1), 500)}"
    api_key = os.environ.get("DUNE_API_KEY", "").strip()
    if not api_key:
        return {
            "engine": "Dune Analytics API",
            "query_id": qid,
            "status": "api_key_required",
            "query_url": page_url,
            "note": "Set DUNE_API_KEY in environment to fetch cached Dune query results directly into Casebook.",
            "columns": [], "rows": [],
        }

    def _default_fetch(url, headers):
        req = Request(url, headers={"User-Agent": "Casebook/0.1", "Accept": "application/json", **headers})
        with urlopen(req, timeout=15) as resp:
            return json.load(resp)

    try:
        body = (fetch_fn or _default_fetch)(api_url, {"X-Dune-API-Key": api_key})
    except (HTTPError, URLError, OSError, ValueError) as err:
        return {"engine": "Dune Analytics API", "query_id": qid, "status": "error", "error": str(err), "query_url": page_url}

    res = body.get("result") or {}
    meta = res.get("metadata") or {}
    rows = res.get("rows") or []
    return {
        "engine": "Dune Analytics API",
        "query_id": qid,
        "status": "ok",
        "execution_id": body.get("execution_id"),
        "execution_ended_at": body.get("execution_ended_at"),
        "query_url": page_url,
        "columns": meta.get("column_names") or (list(rows[0].keys()) if rows else []),
        "row_count": len(rows),
        "rows": rows,
    }


def list_presets():
    return {
        "presets": PRESET_QUERIES,
        "dune_configured": bool(os.environ.get("DUNE_API_KEY", "").strip()),
        "tables": ["wallet_transfers", "wallet_events", "hylo_events", "market_fills", "cb_cases", "cb_labels", "cb_watchlists", "cb_programs"],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sql", help="Run a local read-only SQL query")
    parser.add_argument("--dune", help="Fetch cached results for a numeric Dune query ID")
    args = parser.parse_args()
    try:
        if args.dune:
            print(json.dumps(query_dune(args.dune), indent=2))
        elif args.sql:
            print(json.dumps(run_local_sql(args.sql), indent=2))
        else:
            print(json.dumps(list_presets(), indent=2))
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as err:
        parser.exit(1, f"{err}\n")
