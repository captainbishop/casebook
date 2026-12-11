"""Index the finalized address history returned by a Solana RPC provider."""

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3

from evidence import SPL_PROGRAMS, parse_receipt, rpc, valid_key
from solana_trace import load_transaction


PAGE_SIZE = 100
RESULT_SIZE = 24
EXPLORER = "https://explorer.solana.com/tx/"
SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
    wallet TEXT, address TEXT, origin TEXT, cursor TEXT, pages INTEGER DEFAULT 0,
    exhausted INTEGER DEFAULT 0, PRIMARY KEY (wallet, address)
);
CREATE TABLE IF NOT EXISTS events (
    wallet TEXT, signature TEXT, slot INTEGER, state TEXT,
    attempts INTEGER DEFAULT 0, error TEXT, PRIMARY KEY (wallet, signature)
);
CREATE TABLE IF NOT EXISTS mentions (
    wallet TEXT, signature TEXT, address TEXT, PRIMARY KEY (wallet, signature, address)
);
CREATE TABLE IF NOT EXISTS inventory (
    wallet TEXT, program TEXT, slot INTEGER, account_count INTEGER, error TEXT,
    PRIMARY KEY (wallet, program)
);
CREATE TABLE IF NOT EXISTS transfers (
    wallet TEXT, signature TEXT, path TEXT, slot INTEGER, counterparty TEXT,
    direction TEXT, asset TEXT, amount TEXT, PRIMARY KEY (wallet, signature, path)
);
CREATE INDEX IF NOT EXISTS events_by_wallet ON events(wallet, slot DESC, signature);
CREATE INDEX IF NOT EXISTS transfers_by_counterparty ON transfers(wallet, counterparty, slot DESC);
"""


def observe_token_accounts(db, wallet, read):
    for program in sorted(SPL_PROGRAMS):
        try:
            result = read("getTokenAccountsByOwner", [wallet, {"programId": program}, {
                "encoding": "jsonParsed", "commitment": "finalized",
            }])
            if not isinstance(result, dict) or not isinstance(result.get("value"), list):
                raise RuntimeError("The provider did not return a token-account inventory.")
            slot = (result.get("context") or {}).get("slot")
            if type(slot) is not int or slot < 0:
                raise RuntimeError("The provider did not return a finalized inventory slot.")
            accounts = []
            for item in result["value"]:
                account = item["account"]
                parsed = account["data"]["parsed"]
                if (account["owner"] != program or parsed["type"] != "account"
                        or parsed["info"]["owner"] != wallet or not valid_key(item.get("pubkey"), 32)):
                    raise RuntimeError("A token-account record did not match the requested owner and program.")
                accounts.append((wallet, item["pubkey"], "current_token_account"))
            with db:
                db.executemany("INSERT OR IGNORE INTO sources(wallet,address,origin) VALUES (?,?,?)", accounts)
                db.execute("INSERT OR REPLACE INTO inventory VALUES (?,?,?,?,NULL)",
                           (wallet, program, slot, len(accounts)))
        except (RuntimeError, OSError, KeyError, TypeError) as error:
            with db:
                db.execute("""
                    INSERT INTO inventory(wallet,program,error) VALUES (?,?,?)
                    ON CONFLICT(wallet,program) DO UPDATE SET error=excluded.error
                """, (wallet, program, str(error)))


def index_page(db, wallet, source, cursor, pages, read):
    options = {"commitment": "finalized", "limit": PAGE_SIZE}
    if cursor is not None:
        options["before"] = cursor
    result = read("getSignaturesForAddress", [source, options])
    if not isinstance(result, list) or len(result) > PAGE_SIZE:
        raise RuntimeError("The provider did not return a signature page.")
    signatures, events = set(), []
    last_slot = None
    for row in result:
        signature, slot = row["signature"], row["slot"]
        if (not valid_key(signature, 64) or signature == cursor or signature in signatures or type(slot) is not int
                or slot < 0 or "err" not in row or (last_slot is not None and slot > last_slot)):
            raise RuntimeError("The provider returned an invalid or repeated signature page.")
        last_slot = slot
        signatures.add(signature)
        events.append((wallet, signature, slot, "failed" if row["err"] is not None else "pending"))
    last = events[-1][1] if events else cursor
    with db:
        updated = db.execute(
            "UPDATE sources SET cursor=?, exhausted=?, pages=pages+1 WHERE wallet=? AND address=? AND pages=? AND cursor IS ?",
            (last, not events, wallet, source, pages, cursor),
        )
        if not updated.rowcount:
            return
        db.executemany("INSERT OR IGNORE INTO events(wallet,signature,slot,state) VALUES (?,?,?,?)", events)
        db.executemany("INSERT OR IGNORE INTO mentions VALUES (?,?,?)",
                       ((wallet, signature, source) for signature in signatures))


def index_receipt(db, wallet, signature, slot, read):
    raw, message, meta = load_transaction(signature, "jsonParsed", read)
    if raw["slot"] != slot or "err" not in meta or meta["err"] is not None:
        raise RuntimeError("The finalized receipt disagreed with its signature record.")
    keys = message["accountKeys"]
    receipt = parse_receipt(signature, raw)
    accounts = set()
    for row in [*(meta.get("preTokenBalances") or []), *(meta.get("postTokenBalances") or [])]:
        if row.get("owner") != wallet or row.get("programId") not in (None, *SPL_PROGRAMS):
            continue
        key = keys[row["accountIndex"]]["pubkey"]
        if valid_key(key, 32):
            accounts.add(key)
    transfers = []
    for move in receipt["transfers"]:
        source = move.get("source_owner") or move["source"]
        destination = move.get("destination_owner") or move["destination"]
        if source == wallet and destination != wallet:
            counterparty, direction = destination, "out"
        elif destination == wallet and source != wallet:
            counterparty, direction = source, "in"
        else:
            continue
        if valid_key(counterparty, 32):
            transfers.append((wallet, signature, move["path"], slot, counterparty, direction,
                              move["asset"], move["atomic"]))
    with db:
        db.executemany("INSERT OR IGNORE INTO sources(wallet,address,origin) VALUES (?,?,?)",
                       ((wallet, key, "token_account_seen_in_receipt") for key in accounts))
        db.executemany("INSERT OR IGNORE INTO transfers VALUES (?,?,?,?,?,?,?,?)", transfers)
        db.execute("UPDATE events SET state='indexed', error=NULL WHERE wallet=? AND signature=?", (wallet, signature))


def archive_view(db, wallet, offset, errors):
    db.row_factory = sqlite3.Row
    sources = db.execute("SELECT address,origin,cursor,pages,exhausted FROM sources WHERE wallet=? ORDER BY origin,address",
                         (wallet,)).fetchall()
    counts = dict(db.execute("SELECT state,count(*) FROM events WHERE wallet=? GROUP BY state", (wallet,)))
    events = db.execute(
        "SELECT signature,slot,state,error FROM events WHERE wallet=? ORDER BY slot DESC,signature LIMIT ? OFFSET ?",
        (wallet, RESULT_SIZE, offset),
    ).fetchall()
    inventory = db.execute("SELECT program,slot,account_count,error FROM inventory WHERE wallet=? ORDER BY program",
                           (wallet,)).fetchall()
    neighbors = db.execute("""
        SELECT counterparty,count(*) AS transfer_count,min(slot) AS first_slot,max(slot) AS last_slot,
               (SELECT t.signature FROM transfers AS t WHERE t.wallet=links.wallet
                AND t.counterparty=links.counterparty ORDER BY slot DESC,signature LIMIT 1) AS sample_signature
        FROM transfers AS links WHERE wallet=? GROUP BY counterparty
        ORDER BY last_slot DESC,counterparty LIMIT ? OFFSET ?
    """, (wallet, RESULT_SIZE, offset))
    return {
        "address": wallet, "offset": offset, "page_size": RESULT_SIZE, "errors": errors,
        "scope": "Finalized mentions for the address and token accounts discovered in current inventory or indexed receipts.",
        "coverage": {"sources": [dict(row) for row in sources], "inventory": [dict(row) for row in inventory],
                     "receipt_counts": counts,
                     "all_discovered_sources_exhausted": bool(sources) and all(row["exhausted"] for row in sources),
                     "undiscovered_historical_token_accounts_possible": True},
        "events": [{**dict(row), "source": EXPLORER + row["signature"], "observed_via": [
            value[0] for value in db.execute("SELECT address FROM mentions WHERE wallet=? AND signature=? ORDER BY address",
                                            (wallet, row["signature"]))]} for row in events],
        "counterparties": [{**dict(row), "source": EXPLORER + row["sample_signature"]} for row in neighbors],
    }


def wallet_archive(wallet, *, pages=0, receipts=0, offset=0, store=None, read=None):
    if not valid_key(wallet, 32):
        raise ValueError("Enter a valid Solana address.")
    if not (0 <= pages <= 100 and 0 <= receipts <= 100 and 0 <= offset <= 2**31 - 1):
        raise ValueError("Use up to 100 pages or receipts per pass, and a nonnegative offset.")
    store = Path(store or os.environ.get("CASEBOOK_WALLET_STORE", Path.home() / ".casebook/wallets.sqlite3")).expanduser()
    read = read or rpc
    store.parent.mkdir(parents=True, exist_ok=True)
    errors = {}
    with closing(sqlite3.connect(store, timeout=10)) as db:
        db.executescript(SCHEMA)
        if pages:
            with db:
                db.execute("INSERT OR IGNORE INTO sources(wallet,address,origin) VALUES (?,?,?)", (wallet, wallet, "address"))
            observe_token_accounts(db, wallet, read)
        for _ in range(pages):
            entry = db.execute("""
                SELECT address,cursor,pages FROM sources WHERE wallet=? AND exhausted=0
                ORDER BY pages,origin,address LIMIT 1
            """, (wallet,)).fetchone()
            if not entry:
                break
            try:
                index_page(db, wallet, *entry, read)
            except (RuntimeError, OSError, KeyError, TypeError) as error:
                errors[entry[0]] = str(error)
                break
        retry = db.execute("""
            SELECT signature,slot FROM events WHERE wallet=? AND state='pending'
            ORDER BY attempts,slot DESC,signature LIMIT ?
        """, (wallet, receipts)).fetchall()
        for signature, slot in retry:
            try:
                index_receipt(db, wallet, signature, slot, read)
            except (LookupError, RuntimeError, OSError, KeyError, TypeError, IndexError) as error:
                with db:
                    db.execute("""
                        UPDATE events SET attempts=attempts+1,error=? WHERE wallet=? AND signature=? AND state='pending'
                    """, (str(error), wallet, signature))
        return archive_view(db, wallet, offset, errors)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("address")
    parser.add_argument("--pages", type=int, default=2)
    parser.add_argument("--receipts", type=int, default=12)
    parser.add_argument("--offset", type=int, default=0)
    args = parser.parse_args()
    try:
        print(json.dumps(wallet_archive(args.address, pages=args.pages, receipts=args.receipts, offset=args.offset), indent=2))
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, f"{error}\n")
