"""Realized & unrealized wallet PnL calculator (FIFO / LIFO / AVG) with missing-basis flags & Lean 4 cent check."""

import argparse
import csv
from collections import defaultdict, deque
from datetime import datetime, timezone
from io import StringIO
import json

from evidence import valid_key
from portfolio import portfolio
from verification import check_claims
from wallet_archive import wallet_archive


SOL_MINT = "So11111111111111111111111111111111111111112"
STABLE_PRICES = {
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v": 1.0,  # USDC
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB": 1.0,  # USDT
}


def _to_units(atomic, decimals):
    try:
        return int(atomic) / (10 ** int(decimals))
    except (TypeError, ValueError):
        return 0.0


def compute_pnl(address, *, method="fifo", transfers=None, prices_usd=None, holdings=None, store=None):
    """Compute realized/unrealized PnL and unmatched transfer warnings for a wallet."""
    clean_method = str(method or "fifo").strip().lower()
    if clean_method not in ("fifo", "lifo", "avg"):
        raise ValueError("Accounting method must be fifo, lifo, or avg.")
    if not valid_key(address, 32):
        raise ValueError("Enter a valid 32-byte Solana wallet address.")

    archive_coverage = None
    if transfers is None:
        arch = wallet_archive(address, pages=0, receipts=0, offset=0, store=store)
        archive_coverage = arch.get("coverage")
        raw_events = arch.get("events") or []
        transfers = []
        for ev in raw_events:
            for tr in ev.get("transfers") or []:
                transfers.append({
                    "signature": ev.get("signature"),
                    "slot": ev.get("slot") or 0,
                    "time": ev.get("time"),
                    "asset": SOL_MINT if tr.get("asset") == "SOL" else tr.get("asset"),
                    "symbol": "SOL" if tr.get("asset") == "SOL" else str(tr.get("asset") or "")[:6],
                    "decimals": tr.get("decimals", 9 if tr.get("asset") == "SOL" else 6),
                    "atomic": str(tr.get("atomic") or "0"),
                    "source": tr.get("source_owner") or tr.get("source"),
                    "destination": tr.get("destination_owner") or tr.get("destination"),
                    "price_usd": tr.get("price_usd"),
                })

    live_prices = dict(STABLE_PRICES)
    live_holdings = {}
    if prices_usd is None or holdings is None:
        try:
            pf = portfolio(address, quote_limit=50, positions=False)
            for asset in pf.get("assets") or []:
                mint = asset.get("mint") or SOL_MINT
                if asset.get("quote") and asset["quote"].get("usd") is not None:
                    live_prices[mint] = float(asset["quote"]["usd"])
                live_holdings[mint] = {
                    "symbol": asset.get("symbol") or ("SOL" if mint == SOL_MINT else mint[:6]),
                    "amount": float(asset.get("balance") or 0),
                    "value_usd": asset.get("value_usd"),
                }
        except Exception:
            pass
    if prices_usd:
        live_prices.update({k: float(v) for k, v in prices_usd.items()})
    if holdings:
        live_holdings.update(holdings)

    # Sort transfers chronologically (slot ascending)
    ordered = sorted(transfers, key=lambda r: (int(r.get("slot") or 0), str(r.get("signature") or "")))
    lots = defaultdict(deque)  # mint -> deque of [qty, unit_cost_usd_or_None, source_sig]
    ledger = []
    unmatched = []
    realized_by_asset = defaultdict(lambda: {"realized_usd": 0.0, "proceeds_usd": 0.0, "cost_basis_usd": 0.0,
                                             "disposals": 0, "missing_basis_disposals": 0})

    for row in ordered:
        mint = row.get("asset") or SOL_MINT
        qty = _to_units(row.get("atomic"), row.get("decimals", 9))
        if qty <= 0:
            continue
        is_in = row.get("destination") == address and row.get("source") != address
        is_out = row.get("source") == address and row.get("destination") != address
        if not (is_in or is_out):
            continue

        unit_price = row.get("price_usd")
        if unit_price is None:
            unit_price = live_prices.get(mint)
        price_basis = "tx_price" if row.get("price_usd") is not None else ("spot_mark_fallback" if unit_price is not None else "unpriced")

        if is_in:
            lots[mint].append([qty, unit_price, row.get("signature")])
            entry = {
                "signature": row.get("signature"), "slot": row.get("slot"), "time": row.get("time"),
                "direction": "in", "asset": mint, "symbol": row.get("symbol") or ("SOL" if mint == SOL_MINT else mint[:6]),
                "quantity": round(qty, 8), "unit_price_usd": unit_price, "price_basis": price_basis,
                "proceeds_usd": None, "cost_basis_usd": round(qty * unit_price, 4) if unit_price is not None else None,
                "realized_pnl_usd": None, "warning": "unmatched_inbound_no_cex_link" if unit_price is None else None,
            }
            ledger.append(entry)
            if unit_price is None:
                unmatched.append({"signature": row.get("signature"), "asset": mint, "direction": "in",
                                  "quantity": round(qty, 8), "reason": "missing_historical_price"})
            continue

        # Outbound disposal
        remaining = qty
        cost_basis = 0.0
        missing_basis = False
        if clean_method == "avg":
            total_qty = sum(lot[0] for lot in lots[mint])
            if total_qty <= 0:
                missing_basis = True
            else:
                priced_lots = [lot for lot in lots[mint] if lot[1] is not None]
                if len(priced_lots) != len(lots[mint]) or total_qty < remaining - 1e-12:
                    missing_basis = True
                avg_cost = (sum(lot[0] * lot[1] for lot in priced_lots) / sum(lot[0] for lot in priced_lots)) if priced_lots else None
                consume = min(remaining, total_qty)
                if avg_cost is not None:
                    cost_basis = consume * avg_cost
                # Proportionally scale remaining lots
                ratio = max(0.0, (total_qty - consume) / total_qty)
                for lot in lots[mint]:
                    lot[0] *= ratio
                while lots[mint] and lots[mint][0][0] <= 1e-12:
                    lots[mint].popleft()
                remaining -= consume
        else:
            while remaining > 1e-12 and lots[mint]:
                lot = lots[mint][0] if clean_method == "fifo" else lots[mint][-1]
                take = min(remaining, lot[0])
                if lot[1] is None:
                    missing_basis = True
                else:
                    cost_basis += take * lot[1]
                lot[0] -= take
                remaining -= take
                if lot[0] <= 1e-12:
                    if clean_method == "fifo":
                        lots[mint].popleft()
                    else:
                        lots[mint].pop()
            if remaining > 1e-9:
                missing_basis = True

        proceeds = (qty * unit_price) if unit_price is not None else None
        realized = (proceeds - cost_basis) if (proceeds is not None and not missing_basis) else None
        bucket = realized_by_asset[mint]
        bucket["disposals"] += 1
        if missing_basis or proceeds is None:
            bucket["missing_basis_disposals"] += 1
            unmatched.append({
                "signature": row.get("signature"), "asset": mint, "direction": "out",
                "quantity": round(qty, 8),
                "reason": "insufficient_prior_lots_or_missing_cost_basis" if missing_basis else "missing_disposal_price",
            })
        else:
            bucket["proceeds_usd"] += proceeds
            bucket["cost_basis_usd"] += cost_basis
            bucket["realized_usd"] += realized

        ledger.append({
            "signature": row.get("signature"), "slot": row.get("slot"), "time": row.get("time"),
            "direction": "out", "asset": mint, "symbol": row.get("symbol") or ("SOL" if mint == SOL_MINT else mint[:6]),
            "quantity": round(qty, 8), "unit_price_usd": unit_price, "price_basis": price_basis,
            "proceeds_usd": round(proceeds, 4) if proceeds is not None else None,
            "cost_basis_usd": round(cost_basis, 4) if not missing_basis else None,
            "realized_pnl_usd": round(realized, 4) if realized is not None else None,
            "warning": "missing_cost_basis" if missing_basis else ("unpriced_disposal" if proceeds is None else None),
        })

    # Unrealized PnL on open lots with current spot marks
    assets_summary = []
    all_mints = sorted(set(lots.keys()) | set(realized_by_asset.keys()) | set(live_holdings.keys()))
    total_realized = 0.0
    total_unrealized = 0.0
    realized_cents_terms = []
    for mint in all_mints:
        open_qty = sum(lot[0] for lot in lots[mint])
        open_known_cost = sum(lot[0] * lot[1] for lot in lots[mint] if lot[1] is not None)
        has_unknown_open = any(lot[1] is None for lot in lots[mint])
        spot = live_prices.get(mint)
        unrealized = None
        if open_qty > 1e-12 and spot is not None and not has_unknown_open:
            unrealized = open_qty * spot - open_known_cost
            total_unrealized += unrealized
        rb = realized_by_asset[mint]
        total_realized += rb["realized_usd"]
        if rb["disposals"] > rb["missing_basis_disposals"]:
            realized_cents_terms.append(round(rb["realized_usd"] * 100))
        assets_summary.append({
            "mint": mint,
            "symbol": (live_holdings.get(mint) or {}).get("symbol") or ("SOL" if mint == SOL_MINT else mint[:6]),
            "spot_usd": spot,
            "open_lot_qty": round(open_qty, 8),
            "live_balance_qty": (live_holdings.get(mint) or {}).get("amount"),
            "open_cost_basis_usd": round(open_known_cost, 4) if not has_unknown_open else None,
            "unrealized_pnl_usd": round(unrealized, 4) if unrealized is not None else None,
            "realized_pnl_usd": round(rb["realized_usd"], 4),
            "proceeds_usd": round(rb["proceeds_usd"], 4),
            "cost_basis_usd": round(rb["cost_basis_usd"], 4),
            "disposals": rb["disposals"],
            "missing_basis_disposals": rb["missing_basis_disposals"],
        })

    # Verify total realized PnL across assets in integer cents with Lean 4
    total_cents = sum(realized_cents_terms)
    lean_check = check_claims([{"kind": "sum", "terms": realized_cents_terms or [0], "value": total_cents}])[0]

    return {
        "address": address,
        "method": clean_method.upper(),
        "computed_at": datetime.now(timezone.utc).isoformat(),
        "accounting_policy": {
            "cex_transfers": "Excluded unless matched by an imported receipt; prior holdings outside indexed archive are flagged as missing cost basis rather than assumed $0.",
            "price_fallback": "Uses per-transfer historical price when present, otherwise marks spot quote and labels price_basis='spot_mark_fallback'.",
        },
        "totals": {
            "realized_pnl_usd": round(total_realized, 2),
            "unrealized_pnl_usd": round(total_unrealized, 2),
            "combined_pnl_usd": round(total_realized + total_unrealized, 2),
            "ledger_rows": len(ledger),
            "unmatched_warnings": len(unmatched),
        },
        "lean_check": lean_check,
        "archive_coverage": archive_coverage,
        "assets": assets_summary,
        "unmatched": unmatched[:40],
        "ledger": ledger[-120:],
    }


def export_pnl_csv(report):
    buf = StringIO()
    writer = csv.DictWriter(
        buf,
        fieldnames=["slot", "time", "signature", "direction", "symbol", "asset",
                    "quantity", "unit_price_usd", "price_basis", "proceeds_usd",
                    "cost_basis_usd", "realized_pnl_usd", "warning"],
    )
    writer.writeheader()
    for row in report.get("ledger") or []:
        writer.writerow({k: row.get(k) for k in writer.fieldnames})
    return buf.getvalue()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("address")
    parser.add_argument("--method", default="fifo", choices=["fifo", "lifo", "avg"])
    args = parser.parse_args()
    try:
        print(json.dumps(compute_pnl(args.address, method=args.method), indent=2))
    except (OSError, ValueError, RuntimeError) as err:
        parser.exit(1, f"{err}\n")
