"""Ground anadu's proof claims in the records available to its analysis."""

from decimal import Decimal
import re

from verification import check_claims


def signed_flow(records, value):
    amounts = [Decimal(str(row["usd"])) for row in records]
    units = 10 ** max(0, *(-amount.as_tuple().exponent for amount in amounts))
    terms = []
    for amount, row in zip(amounts, records, strict=True):
        numerator, denominator = amount.as_integer_ratio()
        terms.append(row["direction"] * numerator * (units // denominator))
    cents = int(Decimal(format(value, ".2f")) * 100)
    return {"kind": "flow", "terms": terms, "unitsPerDollar": units, "cents": cents}


def verify_replay(case):
    records = case["history"]
    scopes = [("Replay cutoff", records, {"kind": "cutoff", "cutoff": case["cut"],
                                         "times": [row["time"] for row in records]})]
    figures = case["brief"]["figures"]
    if case["market"] == "Spot":
        scopes.append(("Spot net flow", records, signed_flow(records, figures["net_buy_usd"])))
    elif case["market"] == "Perps":
        remaining = [row for row in records if row["actor"] != figures["top_subaccount"]]
        scopes.append(("Perp flow after excluding the selected taker", remaining,
                       signed_flow(remaining, figures["other_net_long_usd"])))
    elif figures.get("contract") is not None:
        contract = figures["contract"]
        fills = [row for row in records if row["instrument"] in {f"{contract} YES", f"{contract} NO", f"{contract} ?"}]
        scopes.append(("Sampled prediction owners", fills,
                       {"kind": "owner_count", "owners": [row["actor"] for row in fills], "count": figures["owners"]}))
    results = check_claims([claim for _, _, claim in scopes])
    return [{**result, "claim": title, "evidence": {"cutoff": case["cut"], "source": case["source"],
                                                  "fill_ids": [row["id"] for row in rows]}}
            for (title, rows, _), result in zip(scopes, results, strict=True)]


def observed_receipt(observed, signature):
    record = observed.get(signature) if isinstance(signature, str) else None
    if not record or record.get("success") is not True:
        raise ValueError("Read the successful finalized receipt before checking this claim.")
    return record


def atomic_integer(value):
    if isinstance(value, str) and re.fullmatch(r"-?[0-9]{1,24}", value):
        value = int(value)
    if type(value) is not int or abs(value) >= 2**80:
        raise ValueError("Use an exact integer in atomic units.")
    return value


def transfer_at(record, path):
    if "transfers" in record:
        transfers = record["transfers"]
    else:
        transfers = [
            {**row, "asset": "SOL", "atomic": row.get("lamports")}
            for field in ("instructions", "inner_system_instructions") for row in record.get(field, [])
            if row.get("instruction") in ("system.transfer", "stake.withdraw", "transfer")
        ]
    matches = [row for row in transfers if row.get("path") == path]
    if len(matches) != 1 or not matches[0].get("asset"):
        raise ValueError("The cited instruction does not identify a decoded transfer.")
    return matches[0]


def transfer_claim(request, observed, kind):
    references = request.get("edges")
    minimum = 2 if kind == "route" else 1
    if not isinstance(references, list) or not minimum <= len(references) <= 6:
        raise ValueError(f"Cite {minimum} to six transfers as signature and instruction path pairs.")
    hops, evidence, seen = [], [], set()
    for ref in references:
        if not isinstance(ref, list) or len(ref) != 2 or not all(isinstance(part, str) for part in ref):
            raise ValueError("Each transfer needs a signature and instruction path.")
        signature, path = ref
        if (signature, path) in seen:
            raise ValueError("Cite each transfer once.")
        seen.add((signature, path))
        if not re.fullmatch(r"[0-9]{1,4}(?:\.[0-9]{1,4})?", path):
            raise ValueError("Use exact instruction paths from the receipts.")
        receipt = observed_receipt(observed, signature)
        transfer = transfer_at(receipt, path)
        outer, separator, inner = path.partition(".")
        if kind == "route" and not (transfer.get("source") and transfer.get("destination")):
            raise ValueError("The route requires the source and destination of each transfer.")
        atomic = atomic_integer(transfer.get("atomic"))
        if atomic < 0:
            raise ValueError("A decoded transfer requires a nonnegative amount.")
        hops.append({"source": transfer.get("source"), "destination": transfer.get("destination"),
                     "asset": transfer["asset"], "signature": signature, "slot": receipt["slot"],
                     "outer": int(outer), "inner": int(inner) + 1 if separator else 0, "atomic": atomic})
        evidence.append({"signature": signature, "path": path, "asset": transfer["asset"], "slot": str(receipt["slot"])})
    if kind == "route":
        return {"kind": "route", "hops": hops}, evidence
    if len({hop["asset"] for hop in hops}) != 1:
        raise ValueError("An atomic transfer total requires a single asset.")
    return {"kind": "sum", "terms": [hop["atomic"] for hop in hops],
            "value": atomic_integer(request.get("value"))}, evidence


def balance_claim(request, observed):
    signature, account = request.get("signature"), request.get("account")
    record = observed_receipt(observed, signature)
    if account == "fee_payer":
        before, after = record.get("fee_payer_pre_lamports"), record.get("fee_payer_post_lamports")
    elif isinstance(account, str):
        balances = record.get("lamport_balances_by_instruction_account_index", {}).get(account, {})
        before, after = balances.get("before"), balances.get("after")
    else:
        raise ValueError("Cite the fee payer or the instruction account index from the receipt.")
    if before is None or after is None:
        raise ValueError("The cited receipt lacks both balances for that account.")
    return {"kind": "sum", "terms": [atomic_integer(after), -atomic_integer(before)],
            "value": atomic_integer(request.get("value"))}, [{"signature": signature, "account": account}]


def verify_agent_claim(request, observed):
    """Check a model proposal against receipts read in the current investigation."""
    kind = request.get("kind") if isinstance(request, dict) else None
    try:
        if kind in ("route", "transfer_total"):
            claim, evidence = transfer_claim(request, observed, kind)
        elif kind == "balance_delta":
            claim, evidence = balance_claim(request, observed)
        else:
            raise ValueError("Choose route, transfer_total, or balance_delta.")
    except ValueError as error:
        return {"status": "unresolved", "reason": str(error)}
    return {**check_claims([claim])[0], "kind": kind, "evidence": evidence}
