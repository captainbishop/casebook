"""Capture bounded public execution tapes for Casebook's first training run."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import gzip
import json
import math
import os
from pathlib import Path
import re
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
GECKO = "https://api.geckoterminal.com/api/v2"
GECKO_PRO = "https://pro-api.coingecko.com/api/v3/onchain"
VELOCITY = "https://data.velocity.exchange"
JUPITER = "https://api.jup.ag/prediction/v1"
SIGNATURE = re.compile(r"[1-9A-HJ-NP-Za-km-z]{64,88}\Z")
ADDRESS = re.compile(r"[1-9A-HJ-NP-Za-km-z]{32,44}\Z")
PERP_MARKETS = ("SOL-PERP", "BTC-PERP", "ETH-PERP", "JUP-PERP")


def fetch(url, query=None, *, headers=None):
    if query:
        url += "?" + urlencode(query)
    req = Request(url, headers={"Accept": "application/json", "User-Agent": "Casebook/0.1"})
    for name, value in (headers or {}).items():
        req.add_unredirected_header(name, value)
    with urlopen(req, timeout=15) as response:
        return json.load(response)


def timestamp(value):
    if isinstance(value, str) and not value.isdigit():
        return int(datetime.fromisoformat(value).timestamp())
    return int(value)


def fill(row_id, ts, actor, direction, usd, signature, slot, instrument):
    try:
        usd = float(usd)
        ts = timestamp(ts)
        slot = int(slot) if slot not in (None, "") else None
    except (TypeError, ValueError, OverflowError):
        return None
    if not (actor and ADDRESS.fullmatch(actor) and direction in (1, -1) and math.isfinite(usd) and usd > 0 and ts > 0):
        return None
    return {
        "id": str(row_id), "time": ts, "actor": actor, "direction": direction, "usd": usd,
        "signature": signature if isinstance(signature, str) and SIGNATURE.fullmatch(signature) else None,
        "slot": slot, "instrument": str(instrument),
    }


def tape(key, market, name, source, records, role):
    return {
        "id": key, "market": market, "name": name, "source": source, "role": role,
        "records": sorted({row["id"]: row for row in records if row}.values(), key=lambda row: (row["time"], row["slot"] or 0, row["id"])),
    }


def collect_spot(pool_limit, pro, existing):
    url = GECKO_PRO if pro else GECKO
    auth = {"x-cg-pro-api-key": os.environ["COINGECKO_PRO_API_KEY"]} if pro else None
    listing = fetch(url + "/networks/solana/dexes/pumpswap/pools", {"page": 1}, headers=auth)["data"]
    pools = {}
    for item in listing:
        mint = item["relationships"]["base_token"]["data"]["id"].removeprefix("solana_")
        pools.setdefault(mint, item["attributes"])

    def read(item):
        mint, pool = item
        full_url = url + "/networks/solana/pools/" + pool["address"] + "/trades"
        records = []
        for entry in fetch(full_url, headers=auth)["data"]:
            a = entry["attributes"]
            kind = a.get("kind")
            direction = {"buy": 1, "sell": -1}.get(kind)
            if (a.get("to_token_address") if kind == "buy" else a.get("from_token_address")) != mint:
                continue
            records.append(fill(entry["id"], a.get("block_timestamp"), a.get("tx_from_address"), direction, a.get("volume_in_usd"), a.get("tx_hash"), a.get("block_number"), mint))
        return tape("spot:" + mint, "Spot", pool["name"], full_url, records, "reported sender")

    pending = [item for item in list(pools.items())[:pool_limit] if "spot:" + item[0] not in existing]
    if pro:
        return read_many(read, pending)
    results, errors = [], []
    for item in pending:
        sleep(2.1)
        try:
            results.append(read(item))
        except HTTPError as exc:
            if exc.code == 429:
                errors.append("Public GeckoTerminal rate limit. Resume to fetch remaining pools after the quota resets.")
                break
            errors.append(str(exc))
        except (URLError, TimeoutError, KeyError, ValueError, TypeError) as exc:
            errors.append(str(exc))
    return results, errors


def collect_perps(existing):
    def read(symbol):
        url = VELOCITY + "/market/" + symbol + "/trades"
        fills = []
        query = {"limit": 50}
        for _ in range(5):
            body = fetch(url, query)
            fills.extend(body["records"])
            page = body.get("meta", {}).get("nextPage")
            if not page or query.get("page") == page:
                break
            query["page"] = page
        records = []
        for a in fills:
            if a.get("action") != "fill":
                continue
            direction = {"long": 1, "short": -1, "buy": 1, "sell": -1}.get(a.get("takerOrderDirection"))
            key = f'{a.get("txSig")}:{a.get("fillRecordId")}:{a.get("txSigIndex")}'
            records.append(fill(key, a.get("ts"), a.get("taker"), direction, a.get("quoteAssetAmountFilled"), a.get("txSig"), a.get("slot"), symbol))
        return tape("perps:" + symbol, "Perps", symbol, url, records, "taker subaccount")

    return read_many(read, [symbol for symbol in PERP_MARKETS if "perps:" + symbol not in existing])


def collect_prediction():
    snapshot = fetch(JUPITER + "/trades")["data"]
    owners = sorted({row["ownerPubkey"] for row in snapshot if ADDRESS.fullmatch(row.get("ownerPubkey") or "")})[:15]

    def read(owner):
        history = []
        for start in range(0, 300, 100):
            body = fetch(JUPITER + "/history", {"start": start, "end": start + 100, "ownerPubkey": owner})
            history.extend(body["data"])
            if not body.get("pagination", {}).get("hasNext"):
                break
        records = []
        for a in history:
            if a.get("eventType") != "order_filled" or a.get("ownerPubkey") != owner or type(a.get("isBuy")) is not bool:
                continue
            try:
                usd = float(a["filledContractsDecimal"]) * float(a["avgFillPriceUsd"]) / 1_000_000
            except (KeyError, ValueError, TypeError):
                continue
            side = "YES" if a.get("isYes") is True else "NO" if a.get("isYes") is False else "?"
            records.append(fill(a.get("id"), a.get("timestamp"), owner, 1 if a["isBuy"] else -1, usd, a.get("signature"), a.get("slot"), f'{a.get("marketId")} {side}'))
        return [row for row in records if row]

    histories, errors = read_many(read, owners)
    cohorts = [[], [], []]
    for index, history in enumerate(histories):
        cohorts[index % len(cohorts)].extend(history)
    tapes = [tape(f"prediction:{i+1}", "Prediction", f"Jupiter Predict sample {i+1}", JUPITER + "/history", rows, "position owner") for i, rows in enumerate(cohorts)]
    return tapes, errors


def read_many(fn, items):
    successful, errors = [], []
    with ThreadPoolExecutor(max_workers=4) as workers:
        operations = [workers.submit(fn, item) for item in items]
        for task in operations:
            try:
                successful.append(task.result())
            except (HTTPError, URLError, TimeoutError, KeyError, ValueError, TypeError) as exc:
                errors.append(f"{type(exc).__name__}: {exc}")
    return successful, errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pools", default=16, type=int, choices=range(4, 21), metavar="4–20")
    parser.add_argument("--pro", action="store_true", help="Use the local CoinGecko Analyst credential for spot reads")
    parser.add_argument("--resume", action="store_true", help="Fill out the existing public snapshot without replacing captured tapes")
    parser.add_argument("--refresh-prediction", action="store_true", help="Update only the prediction tapes in an existing snapshot")
    parser.add_argument("--output", type=Path, default=ROOT / "model" / "fills.json.gz")
    args = parser.parse_args()
    if args.pro and not os.environ.get("COINGECKO_PRO_API_KEY"):
        parser.error("Set COINGECKO_PRO_API_KEY locally before using --pro")
    if args.refresh_prediction and not args.output.exists():
        parser.error("Capture a first snapshot before refreshing prediction")
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    result = {"captured_at": started, "spot_plan": "analyst" if args.pro else "public", "tapes": [], "errors": []}
    if (args.resume or args.refresh_prediction) and args.output.exists():
        with gzip.open(args.output, "rt", encoding="utf-8") as stream:
            previous = json.load(stream)
        if previous["spot_plan"] != result["spot_plan"]:
            parser.error("Use a new snapshot path when changing the spot data plan")
        result["tapes"] = [item for item in previous["tapes"] if item["records"]]
        result["captured_at"] = previous["captured_at"]
        result["previous_errors"] = previous.get("previous_errors", []) + previous.get("errors", [])
    existing = {item["id"] for item in result["tapes"]}
    jobs = [("Spot", lambda: collect_spot(args.pools, args.pro, existing)), ("Perps", lambda: collect_perps(existing))]
    if args.refresh_prediction:
        jobs = [("Prediction", collect_prediction)]
    elif not any(item.startswith("prediction:") for item in existing):
        jobs.append(("Prediction", collect_prediction))
    with ThreadPoolExecutor(max_workers=3) as executor:
        for (market, _), job in zip(jobs, [executor.submit(fn) for _, fn in jobs]):
            try:
                tapes, errors = job.result()
            except (HTTPError, URLError, TimeoutError, KeyError, ValueError, TypeError) as exc:
                tapes, errors = [], [str(exc)]
            if market == "Prediction" and args.refresh_prediction:
                prior_size = sum(len(item["records"]) for item in result["tapes"] if item["market"] == market)
                if sum(len(item["records"]) for item in tapes) <= prior_size:
                    errors.append("The refreshed prediction sample had no more fills than the saved snapshot.")
                    tapes = []
                else:
                    result["tapes"] = [item for item in result["tapes"] if item["market"] != market]
            result["tapes"].extend(tapes)
            result["errors"].extend(f"{market}: {error}" for error in errors)
            print(f'{market}: {sum(len(item["records"]) for item in tapes):,} fills in {len(tapes)} tapes, {len(errors)} source errors', flush=True)
    result["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    pending = args.output.with_suffix(".tmp")
    with gzip.open(pending, "wt", encoding="utf-8") as stream:
        json.dump(result, stream, separators=(",", ":"), allow_nan=False)
    pending.replace(args.output)
    print(f"Saved {args.output}")


if __name__ == "__main__":
    main()
