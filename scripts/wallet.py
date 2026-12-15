"""Read address mentions and protocol-reported position snapshots."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import re
from urllib.error import URLError

from collect import fetch
from evidence import receipt, rpc, valid_key


def wallet_history(address, before=None, until=None):
    if not valid_key(address, 32):
        raise ValueError("Enter a valid Solana address.")
    page_size = 6
    options = {"commitment": "finalized", "limit": page_size}
    for key, value in (("before", before), ("until", until)):
        if value is not None:
            if not valid_key(value, 64):
                raise ValueError("The history cursor must be a transaction signature.")
            options[key] = value
    entries = rpc("getSignaturesForAddress", [address, options])
    if not isinstance(entries, list):
        raise RuntimeError("The Solana provider did not return address history.")

    def read_entry(item):
        sig = item["signature"]
        header = {"signature": sig, "slot": item["slot"], "time": item.get("blockTime"),
                  "source": "https://explorer.solana.com/tx/" + sig}
        if item.get("err") is not None:
            return {**header, "state": "failed"}
        try:
            return {**receipt(sig), "state": "decoded"}
        except (RuntimeError, LookupError, URLError, TimeoutError) as error:
            return {**header, "state": "unavailable", "reason": str(error)}

    with ThreadPoolExecutor(max_workers=2) as workers:
        events = list(workers.map(read_entry, entries))
    return {"address": address, "events": events,
            "next": entries[-1]["signature"] if len(entries) == page_size else None}


_UTC_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


def _parse_utc_timestamp(around_utc):
    raw = str(around_utc or "").strip()
    if not raw:
        raise ValueError("Provide a UTC timestamp such as 2026-12-14T21:12:00Z.")
    if re.fullmatch(r"\d{9,11}", raw):
        return int(raw)
    cleaned = re.sub(r"\s*UTC\s*$", "", raw, flags=re.IGNORECASE).strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", cleaned):
        cleaned += "T12:00:00Z"
    elif cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    elif " " in cleaned and "+" not in cleaned:
        cleaned = cleaned.replace(" ", "T") + "+00:00"
    elif "+" not in cleaned and "T" in cleaned:
        cleaned += "+00:00"
    try:
        dt = datetime.fromisoformat(cleaned)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp())
    except ValueError:
        pass
    m = re.search(
        r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2})(?:,?\s*(\d{4}))?.*?(\d{1,2}):(\d{2})",
        raw, re.IGNORECASE,
    )
    if m:
        year = int(m.group(3)) if m.group(3) else datetime.now(timezone.utc).year
        dt = datetime(year, _UTC_MONTHS[m.group(1)[:3].lower()], int(m.group(2)),
                      int(m.group(4)), int(m.group(5)), tzinfo=timezone.utc)
        return int(dt.timestamp())
    raise ValueError(f"Could not parse UTC timestamp '{around_utc}'. Use ISO-8601 e.g. 2026-12-14T21:12:00Z.")


def wallet_history_window(address, around_utc, *, window_minutes=90, max_pages=15, read=None):
    """Scan Solana signatures backward until reaching [target - window, target + window] around a UTC incident time."""
    if not valid_key(address, 32):
        raise ValueError("Enter a valid Solana address.")
    target_ts = _parse_utc_timestamp(around_utc)
    win_mins = max(1, min(int(window_minutes or 90), 1440))
    win_s = win_mins * 60
    start_ts, end_ts = target_ts - win_s, target_ts + win_s
    rpc_fn = read or rpc

    pages_limit = max(1, min(int(max_pages or 15), 20))
    before = None
    pages_scanned = 0
    matched = []
    reached_window = False
    exhausted = False

    for _ in range(pages_limit):
        opts = {"commitment": "finalized", "limit": 100}
        if before:
            opts["before"] = before
        entries = rpc_fn("getSignaturesForAddress", [address, opts])
        if not isinstance(entries, list):
            raise RuntimeError("The Solana provider did not return address history.")
        pages_scanned += 1
        if not entries:
            exhausted = True
            break
        for item in entries:
            bt = item.get("blockTime")
            if not isinstance(bt, int):
                continue
            if bt <= end_ts:
                reached_window = True
            if start_ts <= bt <= end_ts:
                sig = item["signature"]
                matched.append({
                    "signature": sig,
                    "slot": item.get("slot"),
                    "block_time_utc": datetime.fromtimestamp(bt, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "delta_seconds": bt - target_ts,
                    "state": "failed" if item.get("err") is not None else "ok",
                    "source": "https://explorer.solana.com/tx/" + sig,
                })
        last_bt = entries[-1].get("blockTime")
        before = entries[-1].get("signature")
        if isinstance(last_bt, int) and last_bt < start_ts:
            reached_window = True
            break
        if len(entries) < 100:
            exhausted = True
            break

    matched.sort(key=lambda row: abs(row["delta_seconds"]))
    return {
        "address": address,
        "around_utc": datetime.fromtimestamp(target_ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window_minutes": win_mins,
        "pages_scanned": pages_scanned,
        "reached_window": reached_window or exhausted,
        "match_count": len(matched),
        "matches": matched[:20],
        "next_before": None if (reached_window or exhausted) else before,
    }


def owned_token_accounts(address, program, read):
    result = read("getTokenAccountsByOwner", [address, {"programId": program}, {
        "encoding": "jsonParsed", "commitment": "finalized",
    }])
    if not isinstance(result, dict) or not isinstance(result.get("value"), list):
        raise RuntimeError("The provider did not return a token-account inventory.")
    slot = (result.get("context") or {}).get("slot")
    if type(slot) is not int or slot < 0:
        raise RuntimeError("The provider did not return a finalized inventory slot.")
    accounts = {}
    for item in result["value"]:
        key, account = item["pubkey"], item["account"]
        parsed = account["data"]["parsed"]
        if (account["owner"] != program or parsed["type"] != "account"
                or parsed["info"]["owner"] != address or not valid_key(key, 32) or key in accounts):
            raise RuntimeError("A token-account record did not match the requested owner and program.")
        accounts[key] = parsed["info"]
    return slot, accounts


def kamino_positions(address):
    if not valid_key(address, 32):
        raise ValueError("Enter a valid Solana address.")
    source = "https://api.kamino.finance/portfolio/" + address
    payload = fetch(source)
    if not isinstance(payload, dict) or not isinstance(payload.get("sections"), dict):
        raise RuntimeError("Kamino did not return section coverage.")
    sections = {}
    for key in ("lending", "multiply", "leverage", "liquidity"):
        state = payload["sections"].get(key) or {}
        positions = payload.get(key)
        sections[key] = {"indexed": state.get("indexed") is True,
                         "slot": state.get("appliedSlot"), "as_of": state.get("positionsRefreshedOn"),
                         "prices_as_of": state.get("pricesRefreshedOn"), "errors": state.get("errors") or [],
                         "positions": positions if isinstance(positions, list) else None}
    return {"address": address, "source": source, "timestamp": payload.get("timestamp"), "sections": sections}
