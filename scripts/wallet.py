"""Read address mentions and protocol-reported position snapshots."""

from concurrent.futures import ThreadPoolExecutor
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
