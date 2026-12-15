"""Value the observed holdings of a Solana address with CoinGecko market data."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext
import json
import os
from urllib.parse import urlencode

from collect import GECKO, GECKO_PRO, fetch
from evidence import SPL_PROGRAMS, rpc, valid_key
from wallet import kamino_positions, owned_token_accounts


CG = "https://api.coingecko.com/api/v3"
CG_PRO = "https://pro-api.coingecko.com/api/v3"
WRAPPED_SOL = "So11111111111111111111111111111111111111112"
EXPLORER = "https://explorer.solana.com/address/"
READ_ERRORS = (OSError, RuntimeError, ValueError, KeyError, TypeError, AttributeError)


def decimal_price(value):
    try:
        amount = Decimal(str(value))
        if amount.is_finite() and amount > 0 and -120 <= amount.adjusted() <= 120:
            return amount
    except (InvalidOperation, ValueError):
        pass
    return None


def native_balance(address, read):
    response = read("getBalance", [address, {"commitment": "finalized"}])
    slot, amount = response["context"]["slot"], response["value"]
    if type(slot) is not int or slot < 0 or type(amount) is not int or not 0 <= amount < 2**64:
        raise RuntimeError("The provider did not return a finalized lamport balance.")
    return slot, amount


def token_holdings(accounts, program):
    holdings = {}
    for address, account in accounts.items():
        mint = account["mint"]
        quantity = account["tokenAmount"]
        decimals, amount = quantity["decimals"], quantity["amount"]
        if (not valid_key(mint, 32) or type(decimals) is not int or not 0 <= decimals <= 255
                or not isinstance(amount, str) or len(amount) > 20 or not amount.isascii()
                or not amount.isdecimal() or int(amount) >= 2**64):
            raise RuntimeError("The provider returned an invalid token balance.")
        if int(amount) == 0:
            continue
        holding = holdings.setdefault(mint, {"kind": "token", "mint": mint, "program": program,
                                             "decimals": decimals, "atomic": 0, "accounts": []})
        if holding["decimals"] != decimals:
            raise RuntimeError("Token accounts reported conflicting decimals for the same mint.")
        holding["atomic"] += int(amount)
        holding["accounts"].append({"address": address, "source": EXPLORER + address, "atomic": amount,
                                    "state": account.get("state")})
    return list(holdings.values())


def _coingecko_auth():
    pro_key = (os.environ.get("COINGECKO_PRO_API_KEY") or "").strip()
    if pro_key:
        return "pro", pro_key, {"x-cg-pro-api-key": pro_key}
    demo_key = (os.environ.get("COINGECKO_DEMO_API_KEY") or "").strip()
    if demo_key:
        return "demo", demo_key, {"x-cg-demo-api-key": demo_key}
    return "public", "", None


def _dexscreener_fallback(mints, market):
    """Keyless fallback pricing via DexScreener if CoinGecko/GeckoTerminal are unavailable or rate-limited."""
    out = {}
    for offset in range(0, len(mints), 30):
        batch = mints[offset:offset + 30]
        url = "https://api.dexscreener.com/tokens/v1/solana/" + ",".join(batch)
        try:
            pairs = market(url)
            if not isinstance(pairs, list):
                continue
            by_mint = {}
            for p in pairs:
                base = (p.get("baseToken") or {}).get("address")
                liq = float(((p.get("liquidity") or {}).get("usd") or 0))
                if base in batch and p.get("priceUsd") and liq >= by_mint.get(base, (-1, None))[0]:
                    by_mint[base] = (liq, p)
            for mint, (_, p) in by_mint.items():
                price = decimal_price(p.get("priceUsd"))
                if price is not None:
                    bt = p.get("baseToken") or {}
                    out[mint] = {
                        "usd": str(price),
                        "name": bt.get("name"),
                        "symbol": bt.get("symbol"),
                        "reported_token_reserve_usd": (p.get("liquidity") or {}).get("usd"),
                        "provider": "DexScreener fallback",
                        "observed_at": datetime.now(timezone.utc).isoformat(),
                        "source": url,
                    }
        except READ_ERRORS:
            continue
    return out


def mark_prices(assets, quote_limit, auth, market, *, tier="public", raw_key=""):
    quotes, errors = {}, {}
    use_pro = bool(auth) and tier == "pro"
    if any(row["kind"] == "sol" for row in assets):
        attempts = []
        if use_pro:
            attempts.append((CG_PRO + "/simple/price", auth, "CoinGecko Pro"))
            if raw_key:
                attempts.append((CG + "/simple/price", {"x-cg-demo-api-key": raw_key}, "CoinGecko Demo"))
        elif auth and tier == "demo":
            attempts.append((CG + "/simple/price", auth, "CoinGecko Demo"))
        attempts.append((CG + "/simple/price", None, "CoinGecko"))
        query = {"ids": "solana", "vs_currencies": "usd", "include_last_updated_at": "true"}
        for endpoint, hdrs, provider_label in attempts:
            try:
                solana = market(endpoint, query, headers=hdrs)["solana"]
                price = decimal_price(solana.get("usd"))
                if price is not None:
                    quotes["SOL"] = {"usd": str(price), "provider": provider_label, "name": "Solana", "symbol": "SOL",
                                     "as_of_unix": solana.get("last_updated_at"), "source": endpoint + "?" + urlencode(query)}
                    errors.pop("sol_price", None)
                    break
            except READ_ERRORS as error:
                errors["sol_price"] = str(error)
                if getattr(error, "code", None) in (400, 401, 403):
                    use_pro = False
    mints = list(dict.fromkeys(row["mint"] for row in assets if row["mint"]))
    if any(row["kind"] == "sol" for row in assets) and "SOL" not in quotes:
        mints = list(dict.fromkeys([WRAPPED_SOL, *mints]))
    batch_limit = 50 if use_pro else 30
    selected = mints[:quote_limit]
    for offset in range(0, len(selected), batch_limit):
        batch = selected[offset:offset + batch_limit]
        gecko_base = GECKO_PRO if use_pro else GECKO
        gecko_hdrs = auth if use_pro else None
        source = gecko_base + "/networks/solana/tokens/multi/" + ",".join(batch)
        try:
            payload = market(source, headers=gecko_hdrs)
        except READ_ERRORS as error:
            if use_pro and getattr(error, "code", None) in (400, 401, 403):
                use_pro = False
                source = GECKO + "/networks/solana/tokens/multi/" + ",".join(batch)
                try:
                    payload = market(source, headers=None)
                except READ_ERRORS as err2:
                    errors[f"token_price_batch_{offset // batch_limit + 1}"] = str(err2)
                    continue
            else:
                errors[f"token_price_batch_{offset // batch_limit + 1}"] = str(error)
                if getattr(error, "code", None) == 429:
                    break
                continue
        for item in payload.get("data", []):
            attributes = item["attributes"]
            mint = attributes["address"]
            if mint not in batch:
                continue
            price = decimal_price(attributes.get("price_usd"))
            quotes[mint] = {"usd": str(price) if price is not None else None,
                            "name": attributes.get("name"), "symbol": attributes.get("symbol"),
                            "reported_token_reserve_usd": attributes.get("total_reserve_in_usd"),
                            "provider": "CoinGecko onchain" if use_pro else "GeckoTerminal",
                            "observed_at": datetime.now(timezone.utc).isoformat(), "source": source}
    # Resilient keyless fallback for any mints that failed due to rate limit or API outages
    missing = [m for m in selected if m not in quotes]
    if missing and errors:
        quotes.update(_dexscreener_fallback(missing, market))
    if "SOL" not in quotes and WRAPPED_SOL in quotes:
        quotes["SOL"] = {**quotes[WRAPPED_SOL], "name": "Solana", "symbol": "SOL", "price_reference": "wrapped_sol"}
    return quotes, errors


def coingecko_wallet(address, auth, market):
    if not auth:
        return {"status": "api_key_required"}
    sections = {}
    for name, page_size in (("balances", 100), ("pnl", 100)):
        source = f"{GECKO_PRO}/wallets/{address}/{name}"
        query = {"networks": "solana", "per_page": page_size, "page": 1}
        link = source + "?" + urlencode(query)
        try:
            result = market(source, query, headers=auth)["data"]["attributes"]
            if result["wallet_address"] != address:
                raise RuntimeError("CoinGecko returned wallet data for a different address.")
            sections[name] = {"status": "reported", "source": link, "data": result}
        except READ_ERRORS as error:
            sections[name] = {"status": "unavailable", "source": link, "error": str(error)}
    return {"status": "requested", "sections": sections}


def portfolio(address, *, quote_limit=60, analytics=False, positions=True, read=None, market=None):
    if not valid_key(address, 32):
        raise ValueError("Enter a valid Solana address.")
    if type(quote_limit) is not int or not 1 <= quote_limit <= 200:
        raise ValueError("Choose a token quote limit from 1 to 200.")
    read, market = read or rpc, market or fetch
    tier, raw_key, auth = _coingecko_auth()
    assets, coverage = [], {}
    with ThreadPoolExecutor(max_workers=3) as workers:
        native = workers.submit(native_balance, address, read)
        inventories = {program: workers.submit(owned_token_accounts, address, program, read)
                       for program in sorted(SPL_PROGRAMS)}
        try:
            slot, amount = native.result()
            coverage["sol"] = {"status": "observed", "slot": slot}
            if amount:
                assets.append({"kind": "sol", "mint": None, "program": None, "atomic": amount, "decimals": 9,
                               "accounts": [{"address": address, "source": EXPLORER + address, "atomic": str(amount)}]})
        except READ_ERRORS as error:
            coverage["sol"] = {"status": "unavailable", "error": str(error)}
        for program, future in inventories.items():
            try:
                slot, accounts = future.result()
                assets.extend(token_holdings(accounts, program))
                coverage[program] = {"status": "observed", "slot": slot, "accounts": len(accounts)}
            except READ_ERRORS as error:
                coverage[program] = {"status": "unavailable", "error": str(error)}
    quotes, errors = mark_prices(assets, quote_limit, auth, market, tier=tier, raw_key=raw_key)
    priced = []
    with localcontext() as context:
        context.prec = 80
        for asset in assets:
            atomic = asset["atomic"]
            balance = Decimal(atomic).scaleb(-asset["decimals"])
            quote = quotes.get(asset["mint"] or "SOL")
            price = decimal_price(quote["usd"]) if quote else None
            value = balance * price if price is not None else None
            asset.update(atomic=str(atomic), balance=format(balance, "f"), quote=quote,
                         value_usd=format(value, "f") if value is not None else None)
            if value is not None:
                priced.append(value)
        total = format(sum(priced, start=Decimal(0)), "f") if priced or not assets else None
    assets.sort(key=lambda row: (row["value_usd"] is None, -(Decimal(row["value_usd"] or "0")), row["mint"] or ""))
    complete = all(row["status"] == "observed" for row in coverage.values())
    report = {"address": address, "source": EXPLORER + address, "observed_at": datetime.now(timezone.utc).isoformat(),
              "assets": assets, "priced_wallet_assets_usd": total if complete or priced else None,
              "unpriced_assets": len(assets) - len(priced), "balance_coverage": coverage, "price_errors": errors,
              "valuation_status": "covered_wallet_assets" if complete and len(priced) == len(assets) else "partial",
              "market_attribution": "https://www.coingecko.com/en/api", "protocol_positions": {}}
    if positions:
        try:
            report["protocol_positions"]["kamino"] = {"status": "reported", **kamino_positions(address)}
        except READ_ERRORS as error:
            report["protocol_positions"]["kamino"] = {"status": "unavailable", "error": str(error)}
    if analytics:
        report["coingecko_wallet"] = coingecko_wallet(address, auth, market)
    return report


def _to_float(val):
    try:
        f = float(val)
        return f if f == f and abs(f) < 1e18 else None
    except (TypeError, ValueError):
        return None


def coingecko_token_intel(mint, *, market_fn=None):
    """Fetch live Solana onchain market, FDV, 24h volume & DEX pool liquidity from CoinGecko Onchain API."""
    mint_str = str(mint or "").strip()
    if not valid_key(mint_str, 32):
        raise ValueError("Provide a valid Base58 Solana token mint address.")

    tier, _, headers = _coingecko_auth()
    call_market = market_fn or fetch
    attempts = []
    if tier == "pro" and headers:
        attempts.append((
            "coingecko_pro_onchain",
            f"{GECKO_PRO}/networks/solana/tokens/{mint_str}?include=top_pools",
            headers,
        ))
    attempts.append((
        "coingecko_onchain",
        f"{GECKO}/networks/solana/tokens/{mint_str}?include=top_pools",
        None,
    ))

    payload = None
    source_used = None
    last_err = None
    for src_name, url, hdrs in attempts:
        try:
            resp = call_market(url, headers=hdrs) if hdrs else call_market(url)
            if isinstance(resp, dict) and isinstance(resp.get("data"), dict):
                payload = resp
                source_used = src_name
                break
        except READ_ERRORS as err:
            last_err = str(err)

    if not payload:
        return {
            "status": "unavailable",
            "mint": mint_str,
            "error": last_err or "CoinGecko onchain token lookup returned no data.",
            "attribution": {"provider": "CoinGecko API", "url": "https://www.coingecko.com/en/api"},
        }

    attrs = (payload.get("data") or {}).get("attributes") or {}
    price_usd = _to_float(attrs.get("price_usd"))
    fdv_usd = _to_float(attrs.get("fdv_usd"))
    mcap_usd = _to_float(attrs.get("market_cap_usd"))
    reserve_usd = _to_float(attrs.get("total_reserve_in_usd"))
    vol_raw = attrs.get("volume_usd")
    vol_24h = _to_float(vol_raw.get("h24") if isinstance(vol_raw, dict) else vol_raw)

    pools = []
    for inc in payload.get("included") or []:
        if not isinstance(inc, dict) or inc.get("type") != "pool":
            continue
        pa = inc.get("attributes") or {}
        rel_dex = ((inc.get("relationships") or {}).get("dex") or {}).get("data") or {}
        p_vol = pa.get("volume_usd")
        p_chg = pa.get("price_change_percentage")
        pools.append({
            "name": pa.get("name") or "",
            "dex": rel_dex.get("id") or "",
            "pool_address": pa.get("address") or "",
            "reserve_usd": _to_float(pa.get("reserve_in_usd")),
            "volume_24h_usd": _to_float(p_vol.get("h24") if isinstance(p_vol, dict) else p_vol),
            "price_change_24h_pct": _to_float(p_chg.get("h24") if isinstance(p_chg, dict) else None),
        })
    pools.sort(key=lambda p: p.get("reserve_usd") or 0.0, reverse=True)
    if (reserve_usd is None or reserve_usd <= 0) and pools:
        reserve_usd = sum(p["reserve_usd"] for p in pools if p.get("reserve_usd"))

    liq_to_fdv_pct = None
    if reserve_usd is not None and fdv_usd and fdv_usd > 0:
        liq_to_fdv_pct = round((reserve_usd / fdv_usd) * 100.0, 2)

    risk_flags = []
    if reserve_usd is not None and reserve_usd < 25_000:
        risk_flags.append(f"Thin DEX liquidity via CoinGecko: ${reserve_usd:,.0f} total pool reserve (< $25K).")
    if liq_to_fdv_pct is not None and liq_to_fdv_pct < 1.0 and (fdv_usd or 0) > 100_000:
        risk_flags.append(f"Low liquidity-to-FDV ratio ({liq_to_fdv_pct}%): high slippage / exit-liquidity risk.")

    return {
        "status": "ok",
        "mint": mint_str,
        "name": attrs.get("name") or "",
        "symbol": attrs.get("symbol") or "",
        "coingecko_coin_id": attrs.get("coingecko_coin_id"),
        "price_usd": price_usd,
        "fdv_usd": fdv_usd,
        "market_cap_usd": mcap_usd,
        "total_reserve_usd": reserve_usd,
        "volume_24h_usd": vol_24h,
        "liquidity_to_fdv_pct": liq_to_fdv_pct,
        "top_pools": pools[:5],
        "market_risk_flags": risk_flags,
        "source": source_used,
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "attribution": {
            "provider": "CoinGecko API",
            "url": "https://www.coingecko.com/en/api",
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("address")
    parser.add_argument("--quote-limit", type=int, default=60)
    parser.add_argument("--analytics", action="store_true")
    parser.add_argument("--no-positions", action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(portfolio(args.address, quote_limit=args.quote_limit, analytics=args.analytics,
                                   positions=not args.no_positions), indent=2, ensure_ascii=True, allow_nan=False))
    except ValueError as error:
        parser.exit(1, f"{error}\n")
