"""Native multi-wallet chronological activity feed & action classifier (swaps, bridges, DeFi, deploys, memos, transfers).

Merges finalized mainnet receipts across named SQLite watchlists or ad-hoc Solana address lists
with native action classification and SOL-volume filtering.
"""

import argparse
from datetime import datetime, timezone
import json

from cases import list_watchlists
from evidence import valid_key
from wallet import wallet_history


SWAP_PROGRAMS = {
    "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4": "Jupiter v6",
    "whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc": "Orca Whirlpools",
    "LBUZKhRxPF3XUpBCjp4YzTKgLccjZhTSDM9YuVaPwxo": "Meteora DLMM",
    "pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA": "PumpSwap",
    "675kPX9MHTjS2zt1qfr1NYHuzeLXfQM9H24wFSUt1Mp8": "Raydium AMM",
    "CAMMCzo5YL8w4VFF8KVHrK22GGUsp5VTaW7grrKgrWqK": "Raydium CLMM",
}
BRIDGE_PROGRAMS = {
    "99vQwtBwYtrqqD9YSXbdum3KBdxPAVxYTaQ3cfnJSrN2": "Relay Protocol",
    "mayan34VedncxdK2XobtvWFDXQASUTBXhUVzt2kKgny": "Mayan Swift",
    "CCTPV2Sm4AdWt5296sk4P66VBZ7bEhcARwFaaS9YPbeC": "Circle CCTP V2",
    "RangohQxaWip6i1twAAnRVLmob9j88fid7sq2DMAATW": "Rango Bridge",
}
DEFI_PROGRAMS = {
    "KLend2g3cP87fffoy8q1mQqGKjrxjC8boSyAYavgmjD": "Kamino Lending",
    "So1endDq2YkqhipRh3WViPa8hdiSpxWy6z3Z6tMCpAo": "Save (Solend)",
    "HYEXCHtHkBagdStcJCp3xbbb9B7sdMdWXFNj6mdsG4hn": "Hylo Exchange",
    "HysTabVUfmQBFcmzu1ctRd1Y1fxd66RBpboy1bmtDSQQ": "Hylo Earn Pool",
    "SPMBzsVUuoHA4Jm6KunbsotaahvVikZs1JyTW6iJvbn": "Sanctum Stake Pool",
    "SQDS4ep65T869zMMBKyuUq6aD6EgTu8psMjkvj52pCf": "Squads v4",
}
MEMO_PROGRAM = "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr"
UPGRADEABLE_LOADER = "BPFLoaderUpgradeab1e11111111111111111111111"


def classify_event(event):
    """Classify a decoded wallet_history event into bridge / swap / defi / deploy / memo / transfer."""
    programs = set(event.get("programs") or [])
    for action in event.get("actions") or []:
        if action.get("program"):
            programs.add(action["program"])
    for tr in event.get("transfers") or []:
        if tr.get("program"):
            programs.add(tr["program"])

    matched_bridges = [BRIDGE_PROGRAMS[p] for p in programs if p in BRIDGE_PROGRAMS]
    matched_swaps = [SWAP_PROGRAMS[p] for p in programs if p in SWAP_PROGRAMS]
    matched_defi = [DEFI_PROGRAMS[p] for p in programs if p in DEFI_PROGRAMS]

    if matched_bridges:
        return "bridge", ", ".join(sorted(set(matched_bridges)))
    if matched_defi:
        return "defi", ", ".join(sorted(set(matched_defi)))
    if matched_swaps or any((a.get("label") or "").lower() == "swap" for a in event.get("actions") or []):
        venue = ", ".join(sorted(set(matched_swaps))) or ((event.get("actions") or [{}])[0].get("venue") or "DEX")
        return "swap", venue
    if UPGRADEABLE_LOADER in programs:
        return "deploy", "BPF Upgradeable Loader"
    if MEMO_PROGRAM in programs and not (event.get("transfers") or []):
        return "memo", "SPL Memo"
    if event.get("transfers"):
        return "transfer", "SOL / SPL Transfer"
    return "other", "Program Call"


def build_multi_wallet_feed(addresses=None, *, list_name=None, action_filter="all", min_sol=0.0,
                            limit_per_wallet=12, store=None, history_fn=None):
    """Merge finalized mainnet events across multiple watched Solana addresses into one classified feed."""
    clean_filter = str(action_filter or "all").strip().lower()
    if clean_filter not in ("all", "swap", "bridge", "defi", "transfer", "deploy", "memo", "other"):
        raise ValueError("action_filter must be all, swap, bridge, defi, transfer, deploy, memo, or other.")
    threshold = max(0.0, float(min_sol or 0.0))

    targets = []
    if addresses:
        for item in addresses:
            addr = item["address"] if isinstance(item, dict) else str(item).strip()
            if not valid_key(addr, 32):
                raise ValueError(f"Invalid Solana address in feed request: {addr}")
            targets.append({
                "address": addr,
                "label": (item.get("label") if isinstance(item, dict) else "") or (addr[:6] + "…" + addr[-4:]),
                "list_name": (item.get("list_name") if isinstance(item, dict) else "Ad-hoc") or "Ad-hoc",
            })
    else:
        wl = list_watchlists(store=store).get("watchlists") or []
        for row in wl:
            if list_name and row.get("list_name") != list_name:
                continue
            targets.append({
                "address": row["address"],
                "label": row.get("label") or (row["address"][:6] + "…" + row["address"][-4:]),
                "list_name": row.get("list_name") or "Default",
            })

    fetch = history_fn or wallet_history
    merged = []
    errors = []
    for target in targets[:8]:
        addr = target["address"]
        try:
            page = fetch(addr)
        except Exception as err:
            errors.append({"address": addr, "label": target["label"], "error": str(err)})
            continue
        for ev in (page.get("events") or [])[:limit_per_wallet]:
            kind, protocol = classify_event(ev)
            if clean_filter != "all" and kind != clean_filter:
                continue
            sol_moved = 0.0
            token_moves = []
            for tr in ev.get("transfers") or []:
                asset = tr.get("asset") or "SOL"
                dec = int(tr.get("decimals") if tr.get("decimals") is not None else (9 if asset == "SOL" else 6))
                amt = int(tr.get("atomic") or 0) / (10 ** dec)
                direction = "in" if (tr.get("destination_owner") or tr.get("destination")) == addr else (
                    "out" if (tr.get("source_owner") or tr.get("source")) == addr else "related"
                )
                if asset == "SOL":
                    sol_moved += amt
                token_moves.append({
                    "asset": "SOL" if asset == "SOL" else asset, "amount": round(amt, 6), "direction": direction,
                    "counterparty": (tr.get("source_owner") or tr.get("source")) if direction == "in"
                    else (tr.get("destination_owner") or tr.get("destination")),
                })
            if threshold > 0 and sol_moved < threshold:
                continue
            merged.append({
                "wallet": addr, "wallet_label": target["label"], "list_name": target["list_name"],
                "signature": ev.get("signature"), "slot": ev.get("slot") or 0, "time": ev.get("time"),
                "action_type": kind, "protocol": protocol, "sol_volume": round(sol_moved, 6),
                "transfers": token_moves[:4], "source": ev.get("source"),
            })

    merged.sort(key=lambda r: (int(r.get("slot") or 0), str(r.get("signature") or "")), reverse=True)
    return {
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "wallets_scanned": len(targets[:8]),
        "action_filter": clean_filter,
        "min_sol": threshold,
        "event_count": len(merged),
        "events": merged[:80],
        "errors": errors,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("addresses", nargs="*", help="Solana addresses (omit to use saved watchlists)")
    parser.add_argument("--filter", dest="action_filter", default="all")
    parser.add_argument("--min-sol", type=float, default=0.0)
    args = parser.parse_args()
    try:
        print(json.dumps(build_multi_wallet_feed(args.addresses or None, action_filter=args.action_filter, min_sol=args.min_sol), indent=2))
    except (OSError, ValueError, RuntimeError) as err:
        parser.exit(1, f"{err}\n")
