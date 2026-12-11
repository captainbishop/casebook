"""Find evidence of shared activity around a Solana mint's launch window."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import json

from evidence import SPL_PROGRAMS, SYSTEM, parse_receipt, rpc, valid_key
from solana_trace import load_transaction, numbered_instructions


LIMIT = 32
EXPLORER = "https://explorer.solana.com/tx/"


def mint_changes(meta, mint):
    balances = []
    for key in ("preTokenBalances", "postTokenBalances"):
        rows = meta.get(key)
        if not isinstance(rows, list):
            return None
        owners = Counter()
        for row in rows:
            if row.get("mint") != mint:
                continue
            amount = (row.get("uiTokenAmount") or {}).get("amount")
            address = row.get("owner")
            if (not valid_key(address, 32) or not isinstance(amount, str) or len(amount) > 20
                    or not amount.isascii() or not amount.isdecimal()):
                return None
            owners[address] += int(amount)
        balances.append(owners)
    return balances[1] - balances[0]


def acquisition(signature, entry, mint, read):
    try:
        raw, _, meta = entry or load_transaction(signature, "jsonParsed", read)
        if "err" not in meta or meta["err"] is not None:
            return None, "receipt_failed"
        changes = mint_changes(meta, mint)
        if changes is None:
            return None, "token_balance_coverage_incomplete"
        if not changes:
            return [], None
        parsed = parse_receipt(signature, raw)
        return [{"owner": owner, "gain_atomic": str(delta), "slot": raw["slot"], "signature": signature,
                 "payer": parsed["fee_payer"], "signers": parsed["signers"], "source": EXPLORER + signature}
                for owner, delta in sorted(changes.items())], None
    except (LookupError, OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
        return None, str(error)


def groups(acquisitions, funding):
    links = defaultdict(dict)
    earliest = {}
    for row in acquisitions:
        key = row["owner"]
        earliest[key] = min(row["slot"], earliest.get(key, row["slot"]))
        labels = [("same_slot", row["slot"]), ("shared_fee_payer", row["payer"])]
        labels.extend(("shared_signer", address) for address in row["signers"] if address != row["payer"])
        for kind, value in labels:
            links[kind, value].setdefault(key, row["signature"])
    for record in funding:
        for move in record["transfers"]:
            recipient = move["destination"]
            if (recipient in earliest and record["slot"] < earliest[recipient]
                    and move["program"] == SYSTEM and move["asset"] == "SOL" and int(move["atomic"]) > 0):
                links["earlier_sol_funder", move["source"]].setdefault(recipient, record["signature"])
    return [{"signal": kind, "value": value, "owners": sorted(owners),
             "evidence": [EXPLORER + sig for sig in sorted(set(owners.values()))]}
            for (kind, value), owners in links.items()
            if len(owners) >= 2 and (kind == "earlier_sol_funder" or len(set(owners.values())) >= 2)]


def launch_cohorts(mint, anchor, *, before=None, slots=64, funding_signatures=(), read=None):
    if not valid_key(mint, 32) or not valid_key(anchor, 64):
        raise ValueError("Enter a mint and a finalized Solana reference signature.")
    if type(slots) is not int or not 1 <= slots <= 10000:
        raise ValueError("Use a launch window of 1 to 10000 slots.")
    if before is not None and not valid_key(before, 64):
        raise ValueError("The pagination cursor must be a transaction signature.")
    if len(funding_signatures) > 8 or any(not valid_key(sig, 64) for sig in funding_signatures):
        raise ValueError("Supply up to eight finalized funding signatures.")
    read = read or rpc
    entry = load_transaction(anchor, "jsonParsed", read)
    raw, message, meta = entry
    if "err" not in meta or meta["err"] is not None:
        raise ValueError("Choose a successful launch reference receipt.")
    initialized = any(ix.get("programId") in SPL_PROGRAMS and parsed.get("type") in ("initializeMint", "initializeMint2")
                      and (parsed.get("info") or {}).get("mint") == mint
                      for _, _, _, ix in numbered_instructions(message, meta) if isinstance(parsed := ix.get("parsed"), dict))
    if not initialized and not any(row.get("mint") == mint for label in ("preTokenBalances", "postTokenBalances")
                                   for row in meta.get(label) or []):
        raise ValueError("The reference receipt does not identify the selected mint.")
    start, stop = raw["slot"], raw["slot"] + slots - 1
    options = {"limit": LIMIT, "commitment": "finalized"}
    if before:
        options["before"] = before
    listed = read("getSignaturesForAddress", [mint, options])
    if not isinstance(listed, list) or len(listed) > LIMIT:
        raise RuntimeError("The provider did not return a mint signature page.")
    candidates = {anchor: entry}
    for row in listed:
        if (start <= row["slot"] <= stop and valid_key(row.get("signature"), 64)
                and "err" in row and row["err"] is None):
            candidates.setdefault(row["signature"], None)
    with ThreadPoolExecutor(max_workers=3) as workers:
        results = list(workers.map(lambda item: acquisition(item[0], item[1], mint, read), candidates.items()))
    gains = [row for result, _ in results for row in result or []]
    errors = {signature: error for signature, (_, error) in zip(candidates, results, strict=True) if error}
    funding = []
    for signature in dict.fromkeys(funding_signatures):
        try:
            evidence, _, _ = load_transaction(signature, "jsonParsed", read)
            funding.append(parse_receipt(signature, evidence))
        except (LookupError, OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
            errors[signature] = str(error)
    return {"mint": mint, "anchor": EXPLORER + anchor, "start_slot": start, "end_slot": stop,
            "anchor_kind": "mint_initialization" if initialized else "mint_activity",
            "acquisitions": sorted(gains, key=lambda row: (row["slot"], row["signature"], row["owner"])),
            "coordination_signals": groups(gains, funding), "errors": errors,
            "coverage": {"mint_mentions_read": len(listed), "receipts_requested": len(candidates),
                         "oldest_mention_slot": listed[-1]["slot"] if listed else None,
                         "next_before": listed[-1]["signature"] if len(listed) == LIMIT else None,
                         "bundle_membership": "unverified"}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mint")
    parser.add_argument("anchor")
    parser.add_argument("--before")
    parser.add_argument("--slots", type=int, default=64)
    parser.add_argument("--funding", action="append", default=[])
    args = parser.parse_args()
    try:
        print(json.dumps(launch_cohorts(args.mint, args.anchor, before=args.before, slots=args.slots,
                                       funding_signatures=args.funding), indent=2))
    except (LookupError, OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"{error}\n")
