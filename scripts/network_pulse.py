"""Live Solana & Ethereum network pulse (latest blocks, TPS, fees, recent txs, and live market prices)."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from evidence import rpc


SOLANA_EXPLORER = "https://explorer.solana.com"
ETHERSCAN = "https://etherscan.io"
EVM_RPCS = (
    "https://ethereum-rpc.publicnode.com",
    "https://eth.llamarpc.com",
    "https://cloudflare-eth.com",
)
VOTE_PROGRAM = "Vote111111111111111111111111111111111111111"

_CACHE_LOCK = threading.Lock()
_CACHE = {"ts": 0.0, "data": None, "refreshing": False}
CACHE_TTL_SECONDS = 25.0


def _refresh_pulse_sync():
    with ThreadPoolExecutor(max_workers=3) as pool:
        f_sol = pool.submit(_solana_pulse)
        f_eth = pool.submit(_ethereum_pulse)
        f_mkt = pool.submit(_market_prices)
        try:
            sol = f_sol.result()
        except Exception as err:
            sol = {"chain": "solana", "status": "unavailable", "error": str(err)}
        try:
            eth = f_eth.result()
        except Exception as err:
            eth = {"chain": "ethereum", "status": "unavailable", "error": str(err)}
        try:
            mkt = f_mkt.result()
        except Exception as err:
            mkt = {"provider": "unavailable", "error": str(err)}

    result = {
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "solana": sol,
        "ethereum": eth,
        "prices": mkt,
    }
    with _CACHE_LOCK:
        _CACHE["ts"] = time.monotonic()
        _CACHE["data"] = result
        _CACHE["refreshing"] = False
    return result


def warm_network_pulse_async():
    """Kick off a non-blocking background refresh so Inspect loads in <50ms."""
    with _CACHE_LOCK:
        if _CACHE["refreshing"]:
            return
        _CACHE["refreshing"] = True

    def _run():
        try:
            _refresh_pulse_sync()
        except Exception:
            with _CACHE_LOCK:
                _CACHE["refreshing"] = False

    threading.Thread(target=_run, daemon=True).start()


def get_network_pulse(*, force=False):
    now = time.monotonic()
    with _CACHE_LOCK:
        cached = _CACHE["data"]
        age = now - _CACHE["ts"]
        if not force and cached is not None:
            if age >= CACHE_TTL_SECONDS and not _CACHE["refreshing"]:
                _CACHE["refreshing"] = True
                threading.Thread(target=_refresh_pulse_sync, daemon=True).start()
            return cached
    return _refresh_pulse_sync()


def _http_json(url, *, payload=None, headers=None, timeout=10):
    hdrs = {"Accept": "application/json", "User-Agent": "Casebook/0.1"}
    if headers:
        hdrs.update(headers)
    data = None
    if payload is not None:
        hdrs["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    req = Request(url, data=data, headers=hdrs)
    with urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _solana_pulse():
    with ThreadPoolExecutor(max_workers=3) as pool:
        f_slot = pool.submit(rpc, "getSlot", [{"commitment": "finalized"}])
        f_epoch = pool.submit(rpc, "getEpochInfo", [{"commitment": "finalized"}])
        f_perf = pool.submit(rpc, "getRecentPerformanceSamples", [1])
        slot = f_slot.result()
        epoch_info = f_epoch.result()
        tps = None
        try:
            samples = f_perf.result()
            if samples and samples[0].get("samplePeriodSecs"):
                s0 = samples[0]
                tps = round(float(s0.get("numNonVoteTransactions") or s0.get("numTransactions") or 0) / float(s0["samplePeriodSecs"]), 1)
        except Exception:
            tps = None

    block = None
    block_slot = slot
    for candidate in (slot, slot - 1, slot - 2):
        try:
            blk = rpc("getBlock", [candidate, {
                "encoding": "json", "transactionDetails": "signatures",
                "rewards": False, "maxSupportedTransactionVersion": 0,
            }])
            if blk:
                block = blk
                block_slot = candidate
                break
        except Exception:
            continue

    recent_txs = []
    block_tx_count = 0
    block_time = None
    blockhash = None
    if block:
        sigs = block.get("signatures") or []
        block_tx_count = len(sigs)
        block_time = block.get("blockTime")
        blockhash = block.get("blockhash")
        # Fetch full details of the first few non-vote transactions only when light; signatures list is already instant!
        for sig in sigs[:10]:
            recent_txs.append({
                "signature": sig,
                "slot": block_slot,
                "time": block_time,
                "source": f"{SOLANA_EXPLORER}/tx/{sig}",
            })

    epoch = epoch_info.get("epoch")
    slot_idx = epoch_info.get("slotIndex") or 0
    slots_in_epoch = epoch_info.get("slotsInEpoch") or 432000
    return {
        "chain": "solana",
        "status": "live",
        "slot": slot,
        "block_slot": block_slot,
        "block_time": block_time,
        "blockhash": blockhash,
        "epoch": epoch,
        "epoch_progress_pct": round((slot_idx / max(slots_in_epoch, 1)) * 100.0, 2),
        "tps": tps,
        "block_tx_count": block_tx_count,
        "recent_transactions": recent_txs,
        "explorer_block": f"{SOLANA_EXPLORER}/block/{block_slot}",
    }


def _ethereum_pulse():
    last_err = None
    custom_eth = (os.environ.get("CASEBOOK_ETHEREUM_RPC") or "").strip()
    endpoints = ([custom_eth] if custom_eth else []) + list(EVM_RPCS)
    for endpoint in endpoints:
        try:
            res = _http_json(
                endpoint,
                payload={"jsonrpc": "2.0", "id": 1, "method": "eth_getBlockByNumber", "params": ["latest", False]},
                timeout=8,
            )
            blk = res.get("result")
            if not isinstance(blk, dict):
                continue
            num = int(blk["number"], 16)
            ts = int(blk["timestamp"], 16) if blk.get("timestamp") else None
            gas_used = int(blk["gasUsed"], 16) if blk.get("gasUsed") else 0
            gas_limit = int(blk["gasLimit"], 16) if blk.get("gasLimit") else 1
            base_fee_wei = int(blk["baseFeePerGas"], 16) if blk.get("baseFeePerGas") else None
            txs = blk.get("transactions") or []
            return {
                "chain": "ethereum",
                "status": "live",
                "block_number": num,
                "block_time": ts,
                "block_hash": blk.get("hash"),
                "tx_count": len(txs),
                "gas_used_pct": round((gas_used / max(gas_limit, 1)) * 100.0, 1),
                "base_fee_gwei": round(base_fee_wei / 1e9, 3) if base_fee_wei is not None else None,
                "recent_transactions": [
                    {"hash": h, "block": num, "time": ts, "source": f"{ETHERSCAN}/tx/{h}"}
                    for h in txs[:8]
                ],
                "explorer_block": f"{ETHERSCAN}/block/{num}",
            }
        except Exception as err:
            last_err = str(err)
            continue
    return {"chain": "ethereum", "status": "unavailable", "error": last_err or "Ethereum RPC unreachable"}


def _market_prices():
    pro_key = (os.environ.get("COINGECKO_PRO_API_KEY") or "").strip()
    demo_key = (os.environ.get("COINGECKO_DEMO_API_KEY") or "").strip()
    qs = urlencode({
        "ids": "solana,ethereum,bitcoin",
        "vs_currencies": "usd",
        "include_24hr_change": "true",
    })
    attempts = []
    if pro_key:
        attempts.append((f"https://pro-api.coingecko.com/api/v3/simple/price?{qs}", {"x-cg-pro-api-key": pro_key}, "CoinGecko Pro"))
        attempts.append((f"https://api.coingecko.com/api/v3/simple/price?{qs}", {"x-cg-demo-api-key": pro_key}, "CoinGecko Demo"))
    elif demo_key:
        attempts.append((f"https://api.coingecko.com/api/v3/simple/price?{qs}", {"x-cg-demo-api-key": demo_key}, "CoinGecko Demo"))
    attempts.append((f"https://api.coingecko.com/api/v3/simple/price?{qs}", None, "CoinGecko Public"))

    for url, hdrs, label in attempts:
        try:
            body = _http_json(url, headers=hdrs, timeout=8)
            if isinstance(body, dict) and "solana" in body:
                return {
                    "provider": label,
                    "SOL": {"usd": body.get("solana", {}).get("usd"), "change_24h": body.get("solana", {}).get("usd_24h_change")},
                    "ETH": {"usd": body.get("ethereum", {}).get("usd"), "change_24h": body.get("ethereum", {}).get("usd_24h_change")},
                    "BTC": {"usd": body.get("bitcoin", {}).get("usd"), "change_24h": body.get("bitcoin", {}).get("usd_24h_change")},
                }
        except (HTTPError, URLError, TimeoutError, ValueError, OSError):
            continue

    # Resilient keyless fallback so market strip never breaks even under rate limits
    out = {"provider": "DexScreener / Public Fallback"}
    for sym, mint in (("SOL", "So11111111111111111111111111111111111111112"),):
        try:
            pairs = _http_json(f"https://api.dexscreener.com/tokens/v1/solana/{mint}", timeout=7)
            if isinstance(pairs, list) and pairs:
                best = max(pairs, key=lambda p: float(((p.get("liquidity") or {}).get("usd") or 0)))
                out[sym] = {"usd": float(best["priceUsd"]), "change_24h": float((best.get("priceChange") or {}).get("h24") or 0)}
        except Exception:
            pass
    return out
