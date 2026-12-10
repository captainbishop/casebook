"""Ask market-specific questions of recorded Solana fills."""

from collections import defaultdict
from math import fsum

from evidence import valid_key


def money(amount):
    return "$" + format(amount, ",.2f")


def directional_amount(net, positive, negative):
    if abs(net) < 0.005:
        return "balanced to the nearest cent"
    return f"{money(abs(net))} net {positive if net > 0 else negative}"


def spot_brief(records):
    buys = fsum(row["usd"] for row in records if row["direction"] > 0)
    sells = fsum(row["usd"] for row in records if row["direction"] < 0)
    sides = defaultdict(set)
    for row in records:
        sides[row["actor"]].add(row["direction"])
    both = sum(len(values) == 2 for values in sides.values())
    net = buys - sells
    return {
        "question": "How much of this turnover was net buying?",
        "finding": f"Across {len(records)} fills, {money(buys + sells)} traded. The balance was "
                   f"{directional_amount(net, 'buying', 'selling')}. "
                   f"{both} of {len(sides)} reported sender addresses traded on both sides.",
        "follow_up": "Open the swap receipts to check for routed trades. A pump-and-dump investigation also needs price, liquidity and later exits.",
        "figures": {"turnover_usd": buys + sells, "buy_usd": buys, "sell_usd": sells,
                    "net_buy_usd": net, "senders": len(sides), "two_sided_senders": both},
    }


def perp_brief(records):
    by_taker = defaultdict(list)
    for row in records:
        by_taker[row["actor"]].append(row)
    turnover = {actor: fsum(row["usd"] for row in fills) for actor, fills in by_taker.items()}
    largest = min(turnover, key=lambda actor: (-turnover[actor], actor))
    net = fsum(row["direction"] * row["usd"] for row in records)
    other = fsum(row["direction"] * row["usd"] for row in records if row["actor"] != largest)
    remaining = (f"Excluding the largest taker by turnover leaves {directional_amount(other, 'long-directed', 'short-directed')}."
                 if len(by_taker) > 1 else "All recorded taker fills came from that subaccount.")
    return {
        "question": "Does the taker-flow imbalance survive removing the largest subaccount?",
        "finding": f"Flow across {len(by_taker)} taker subaccounts was {directional_amount(net, 'long-directed', 'short-directed')}. {remaining}",
        "follow_up": "Compare position size before and after the fills to tell opening trades from closures. Liquidations require their own protocol records.",
        "figures": {"net_long_usd": net, "top_subaccount": largest, "top_turnover_usd": turnover[largest],
                    "other_net_long_usd": other, "subaccounts": len(by_taker)},
    }


def prediction_brief(records):
    by_contract = defaultdict(list)
    for row in records:
        contract, _, side = row["instrument"].rpartition(" ")
        if contract and contract != "None" and side in {"YES", "NO", "?"}:
            by_contract[contract].append(row)
    question = "How many owners traded the busiest prediction contract in this sample?"
    follow_up = "Jupiter history here covers sampled position owners. A market-wide participation or odds claim needs a market-wide fill and quote history."
    if not by_contract:
        return {"question": question, "finding": "These fills have no usable contract identifiers.",
                "follow_up": follow_up, "figures": {}}
    turnover = {contract: fsum(row["usd"] for row in fills) for contract, fills in by_contract.items()}
    contract = min(turnover, key=lambda key: (-turnover[key], key))
    fills = by_contract[contract]
    owners = {row["actor"] for row in fills}
    owner_text = "one sampled position owner" if len(owners) == 1 else f"{len(owners)} sampled position owners"
    return {
        "question": question,
        "finding": f"{contract} had the most recorded turnover at {money(turnover[contract])}. "
                   f"Its {len(fills)} recorded {'fill came' if len(fills) == 1 else 'fills came'} from {owner_text}.",
        "follow_up": follow_up,
        "figures": {"contract": contract, "turnover_usd": turnover[contract], "owners": len(owners),
                    "contract_fills": len(fills), "sample_contracts": len(by_contract)},
    }


def market_brief(market, records):
    if not records:
        raise ValueError("A market brief requires fills through the chosen cutoff.")
    return {"Spot": spot_brief, "Perps": perp_brief, "Prediction": prediction_brief}[market](records)


def address_activity(snapshot, address, through=None):
    if not valid_key(address, 32):
        raise ValueError("Enter a valid Solana account address.")
    if through is not None and not 0 <= through <= 253402300799:
        raise ValueError("Use a valid UTC cutoff.")
    rows = []
    scanned = 0
    for tape in snapshot["tapes"]:
        scanned += len(tape["records"])
        for fill in tape["records"]:
            if fill["actor"] == address and (through is None or fill["time"] <= through):
                rows.append({**fill, "market": tape["market"], "name": tape["name"], "role": tape["role"], "source": tape["source"]})
    rows.sort(key=lambda row: (-row["time"], -(row["slot"] or 0), row["market"], row["id"]))
    return {"address": address, "through": through, "records": rows, "scanned": scanned,
            "snapshot_at": snapshot.get("updated_at", snapshot["captured_at"])}
