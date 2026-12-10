"""Capture and align a pool's historical USD return with the SOL/USD benchmark."""

import argparse
from datetime import datetime, timezone
import json
from math import isfinite
import os
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from collect import GECKO, GECKO_PRO, fetch
from evidence import ROOT, valid_key


def aligned_returns(candles, prices, cutoff):
    # Pool candles are timestamped at the open. A close becomes usable one minute later.
    closes = {int(row[0]) + 60: row[4] for row in candles if isfinite(row[4]) and row[4] > 0}
    sol = {ms // 1000: price for ms, price in prices if ms % 1000 == 0 and isfinite(price) and price > 0}
    common = closes.keys() & sol.keys()
    endpoints = [t for t in common if 0 <= cutoff - t <= 300 and t - 3600 in common]
    if not endpoints:
        return None
    end = max(endpoints)
    start = end - 3600
    token_ratio = closes[end] / closes[start]
    sol_ratio = sol[end] / sol[start]
    return {
        "start": start, "end": end, "token_usd": [closes[start], closes[end]], "sol_usd": [sol[start], sol[end]],
        "token_return_usd": token_ratio - 1, "sol_return_usd": sol_ratio - 1, "token_return_sol": token_ratio / sol_ratio - 1,
    }


def replay_benchmark(capture, case):
    if (capture.get("tape"), capture.get("cut")) != (case["tape"], case["cut"]):
        return None
    pool = urlsplit(case["source"]).path.split("/")[-2]
    if pool != capture.get("pool") or capture.get("mint") != case["tape"].removeprefix("spot:"):
        return None
    measured = aligned_returns(capture["pool_ohlcv"], capture["sol_prices"], case["cut"])
    if measured is None:
        return None
    return {**measured, "symbol": capture["symbol"], "sol_source": capture["sol_source"],
            "pool_source": capture["pool_source"], "retrieved_at": capture["retrieved_at"]}


def collect(case, pro):
    pool = urlsplit(case["source"]).path.split("/")[-2]
    if not valid_key(pool, 32):
        raise ValueError("The selected replay needs a Solana pool address.")
    auth = {"x-cg-pro-api-key": os.environ["COINGECKO_PRO_API_KEY"]} if pro else None
    cutoff = case["cut"]
    candle_params = {"aggregate": 1, "before_timestamp": cutoff // 60 * 60 - 1,
                     "limit": 90, "currency": "usd", "token": "base"}
    pool_url = (GECKO_PRO if pro else GECKO) + f"/networks/solana/pools/{pool}/ohlcv/minute?" + urlencode(candle_params)
    gecko = "https://pro-api.coingecko.com" if pro else "https://api.coingecko.com"
    sol_url = gecko + "/api/v3/coins/solana/market_chart/range?" + urlencode({"vs_currency": "usd", "from": cutoff - 5400, "to": cutoff})
    pool_data = fetch(pool_url, headers=auth)
    sol_data = fetch(sol_url, headers=auth)
    token = pool_data["meta"]["base"]
    if token.get("address") != case["tape"].removeprefix("spot:"):
        raise ValueError("The pool and replay report different base mints.")
    return {
        "cut": cutoff, "tape": case["tape"], "pool": pool, "mint": token["address"], "symbol": token["symbol"],
        "pool_source": pool_url, "sol_source": sol_url, "retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "pool_ohlcv": pool_data["data"]["attributes"]["ohlcv_list"], "sol_prices": sol_data["prices"],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=ROOT / "model" / "cases.json")
    parser.add_argument("--output", type=Path, default=ROOT / "model" / "spot-benchmark.json")
    parser.add_argument("--pro", action="store_true")
    args = parser.parse_args()
    if args.pro and not os.environ.get("COINGECKO_PRO_API_KEY"):
        parser.error("Set COINGECKO_PRO_API_KEY locally before using --pro.")
    case = next(item for item in json.loads(args.cases.read_text(encoding="utf-8")) if item["market"] == "Spot")
    data = collect(case, args.pro)
    result = replay_benchmark(data, case)
    if result is None:
        parser.exit(1, "The feeds have no aligned one-hour pair within five minutes of this cutoff.\n")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    pending = args.output.with_suffix(".tmp")
    pending.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    pending.replace(args.output)
    print(f"Saved {data['symbol']} and SOL/USD observations. One-hour return in SOL: {result['token_return_sol']:+.2%}.")
