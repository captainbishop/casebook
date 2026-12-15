"""Unified cross-chain bridge tracker: Circle CCTP V2, Relay Depository, Mayan/Wormhole, deBridge DLN, and Socket V3."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from cctp import SOLANA_TRANSMITTER, pair_bridge
from evidence import valid_key


RELAY_DEPOSITORY = "99vQwtBwYtrqqD9YSXbdum3KBdxPAVxYTaQ3cfnJSrN2"
MAYAN_SWIFT = "mayan34VedncxdK2XobtvWFDXQASUTBXhUVzt2kKgny"
EVM_TX_RE = re.compile(r"^0x[0-9a-fA-F]{64}$")

MAYAN_CHAIN_NAMES = {
    "1": "solana", "2": "ethereum", "4": "bsc", "5": "polygon",
    "6": "avalanche", "23": "arbitrum", "24": "optimism", "30": "base",
}


def _get_json(url, *, headers=None, timeout=10):
    req = Request(url, headers={"User-Agent": "Casebook/0.1", "Accept": "application/json", **(headers or {})})
    with urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def check_mayan(tx_hash, *, fetch_fn=None):
    """Resolve a Mayan Finance Swift/Wormhole cross-chain swap from a Solana or EVM tx hash."""
    fetch = fetch_fn or _get_json
    url = f"https://explorer-api.mayan.finance/v3/swap/trx/{quote(tx_hash, safe='')}"
    try:
        data = fetch(url)
    except HTTPError as err:
        if err.code == 404:
            return {"protocol": "Mayan / Wormhole", "status": "not_found", "source": url}
        return {"protocol": "Mayan / Wormhole", "status": "error", "error": f"HTTP {err.code}", "source": url}
    except (URLError, OSError, ValueError) as err:
        return {"protocol": "Mayan / Wormhole", "status": "error", "error": str(err), "source": url}
    if not isinstance(data, dict) or not data.get("orderId"):
        return {"protocol": "Mayan / Wormhole", "status": "not_found", "source": url}
    return {
        "protocol": "Mayan / Wormhole",
        "status": "matched",
        "order_id": data.get("orderId"),
        "swap_status": data.get("status"),
        "trader": data.get("trader"),
        "source_chain": MAYAN_CHAIN_NAMES.get(str(data.get("sourceChain")), str(data.get("sourceChain"))),
        "dest_chain": MAYAN_CHAIN_NAMES.get(str(data.get("destChain")), str(data.get("destChain"))),
        "dest_address": data.get("destAddress"),
        "from_token": data.get("fromTokenSymbol"),
        "from_amount": data.get("fromAmount"),
        "to_token": data.get("toTokenSymbol"),
        "to_amount": data.get("toAmount"),
        "source_tx": data.get("sourceTxHash"),
        "fulfill_tx": data.get("fulfillTxHash"),
        "redeem_tx": data.get("redeemTxHash"),
        "initiated_at": data.get("initiatedAt"),
        "completed_at": data.get("completedAt"),
        "source": url,
        "explorer": f"https://explorer.mayan.finance/swap/{data.get('id') or tx_hash}",
    }


def check_wormholescan(tx_hash, *, fetch_fn=None):
    fetch = fetch_fn or _get_json
    url = f"https://api.wormholescan.io/api/v1/operations?txHash={quote(tx_hash, safe='')}"
    try:
        data = fetch(url)
    except (HTTPError, URLError, OSError, ValueError) as err:
        return {"protocol": "Wormholescan", "status": "error", "error": str(err), "source": url}
    ops = data.get("operations") if isinstance(data, dict) else []
    if not ops:
        return {"protocol": "Wormholescan", "status": "not_found", "source": url}
    op = ops[0]
    src = op.get("sourceChain") or {}
    dst = op.get("targetChain") or {}
    return {
        "protocol": "Wormholescan",
        "status": "matched",
        "operation_id": op.get("id"),
        "source_chain": src.get("chainId"),
        "source_tx": src.get("transaction", {}).get("txHash"),
        "dest_chain": dst.get("chainId"),
        "dest_tx": dst.get("transaction", {}).get("txHash"),
        "dest_address": dst.get("to"),
        "source": url,
        "explorer": f"https://wormholescan.io/#/tx/{tx_hash}",
    }


def check_relay(tx_hash, *, request_id=None, trace_fn=None, fetch_fn=None):
    """Extract Relay depository requestId from Solana IDL instruction or query Relay v3 API."""
    fetch = fetch_fn or _get_json
    extracted_id = request_id
    deposit_info = None
    if not extracted_id and valid_key(tx_hash, 64):
        try:
            if trace_fn is None:
                from solana_trace import trace_transaction
                trace_fn = trace_transaction
            tr = trace_fn(tx_hash)
            for ix in tr.get("instructions") or []:
                if ix.get("program") == RELAY_DEPOSITORY and isinstance(ix.get("decoded"), dict):
                    args = ix["decoded"].get("arguments") or {}
                    raw_id = args.get("id")
                    if isinstance(raw_id, list) and len(raw_id) == 32:
                        extracted_id = "0x" + bytes(raw_id).hex()
                    roles = {r["role"]: r["address"] for r in ix["decoded"].get("roles") or [] if r.get("role")}
                    deposit_info = {
                        "instruction": ix["decoded"].get("instruction"),
                        "amount_atomic": str(args.get("amount") or ""),
                        "sender": roles.get("sender") or roles.get("depositor"),
                        "vault": roles.get("vault"),
                        "slot": tr.get("slot"),
                    }
                    break
        except Exception:
            pass

    if not extracted_id and not os.environ.get("RELAY_API_KEY"):
        return {
            "protocol": "Relay Protocol",
            "status": "not_found",
            "note": "No Relay depository instruction found on Solana; set RELAY_API_KEY to query /requests/v3 by hash.",
        }

    result = {
        "protocol": "Relay Protocol",
        "status": "onchain_deposit_decoded" if deposit_info else "not_found",
        "request_id": extracted_id,
        "deposit": deposit_info,
        "explorer": f"https://relay.link/transaction/{extracted_id}" if extracted_id else None,
    }
    if extracted_id:
        status_url = f"https://api.relay.link/intents/status/v3?requestId={quote(extracted_id, safe='')}"
        try:
            st = fetch(status_url)
            result["intent_status"] = st
            result["source"] = status_url
            if st.get("status") in ("success", "pending", "submitted", "refund"):
                result["status"] = "matched"
                result["dest_chain_id"] = st.get("destinationChainId")
                result["dest_txs"] = st.get("txHashes") or []
        except (HTTPError, URLError, OSError, ValueError) as err:
            result["intent_error"] = str(err)

    relay_key = os.environ.get("RELAY_API_KEY", "").strip()
    if relay_key:
        req_url = f"https://api.relay.link/requests/v3?hash={quote(tx_hash, safe='')}"
        try:
            v3 = fetch(req_url, headers={"x-api-key": relay_key})
            reqs = v3.get("requests") or []
            if reqs:
                result["status"] = "matched"
                result["v3_request"] = reqs[0]
                result["source"] = req_url
        except (HTTPError, URLError, OSError, ValueError) as err:
            result["v3_error"] = str(err)
    return result


def check_socket(tx_hash, *, fetch_fn=None):
    """Query Socket public V3 swap status endpoint (supports EVM & cross-chain direct routes)."""
    fetch = fetch_fn or _get_json
    url = f"https://public-backend.socket.tech/v3/swap/status?srcTxHash={quote(tx_hash, safe='')}"
    try:
        data = fetch(url)
    except HTTPError as err:
        if err.code == 404:
            return {"protocol": "Socket V3", "status": "not_found", "source": url}
        return {"protocol": "Socket V3", "status": "error", "error": f"HTTP {err.code}", "source": url}
    except (URLError, OSError, ValueError) as err:
        return {"protocol": "Socket V3", "status": "error", "error": str(err), "source": url}
    return {
        "protocol": "Socket V3",
        "status": "matched" if data else "not_found",
        "data": data,
        "source": url,
    }


def check_debridge(tx_hash, *, fetch_fn=None):
    """Query deBridge DLN public stats API for cross-chain order IDs."""
    fetch = fetch_fn or _get_json
    url = f"https://stats-api.dln.trade/api/Transaction/{quote(tx_hash, safe='')}/orderIds"
    try:
        data = fetch(url)
    except HTTPError as err:
        if err.code in (400, 404):
            return {"protocol": "deBridge DLN", "status": "not_found", "source": url}
        return {"protocol": "deBridge DLN", "status": "error", "error": f"HTTP {err.code}", "source": url}
    except (URLError, OSError, ValueError) as err:
        return {"protocol": "deBridge DLN", "status": "error", "error": str(err), "source": url}
    order_ids = data.get("orderIds") if isinstance(data, dict) else []
    if not order_ids:
        return {"protocol": "deBridge DLN", "status": "not_found", "source": url}
    order_id = order_ids[0]
    order_detail = None
    try:
        order_detail = fetch(f"https://stats-api.dln.trade/api/Orders/{quote(str(order_id), safe='')}")
    except Exception:
        pass
    return {
        "protocol": "deBridge DLN",
        "status": "matched",
        "order_ids": order_ids,
        "order": order_detail,
        "source": url,
        "explorer": f"https://app.debridge.finance/order?orderId={order_id}",
    }


def aggregate_bridge(tx_hash, *, protocol="auto", destination=None, blocks=None, fetch_fn=None, trace_fn=None):
    """Probe cross-chain bridge protocols for a Solana signature or EVM transaction hash."""
    cleaned = str(tx_hash or "").strip()
    is_sol = valid_key(cleaned, 64)
    is_evm = bool(EVM_TX_RE.fullmatch(cleaned))
    if not (is_sol or is_evm):
        raise ValueError("Enter a finalized Solana signature or 0x EVM transaction hash.")

    proto = (protocol or "auto").strip().lower()
    tasks = []
    if proto in ("auto", "cctp") and is_sol:
        def _run_cctp():
            try:
                cctp_res = pair_bridge(cleaned, destination=destination, blocks=blocks)
                return {"protocol": "Circle CCTP V2", "status": "matched", **cctp_res}
            except ValueError:
                return {"protocol": "Circle CCTP V2", "status": "not_found"}
            except Exception as err:
                return {"protocol": "Circle CCTP V2", "status": "error", "error": str(err)}
        tasks.append(_run_cctp)

    if proto in ("auto", "mayan", "wormhole"):
        tasks.append(lambda: check_mayan(cleaned, fetch_fn=fetch_fn))
        if proto == "wormhole":
            tasks.append(lambda: check_wormholescan(cleaned, fetch_fn=fetch_fn))

    if proto in ("auto", "relay"):
        tasks.append(lambda: check_relay(cleaned, trace_fn=trace_fn, fetch_fn=fetch_fn))

    if proto in ("auto", "debridge"):
        tasks.append(lambda: check_debridge(cleaned, fetch_fn=fetch_fn))

    if proto in ("auto", "socket"):
        tasks.append(lambda: check_socket(cleaned, fetch_fn=fetch_fn))

    if len(tasks) > 1 and fetch_fn is None and trace_fn is None:
        with ThreadPoolExecutor(max_workers=len(tasks)) as pool:
            futs = [pool.submit(fn) for fn in tasks]
            results = [f.result() for f in futs]
    else:
        results = [fn() for fn in tasks]

    matched = [r for r in results if r.get("status") in ("matched", "onchain_deposit_decoded")]
    return {
        "tx_hash": cleaned,
        "chain_guess": "solana" if is_sol else "evm",
        "protocol_filter": proto,
        "matched_count": len(matched),
        "primary_match": matched[0] if matched else None,
        "providers": results,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tx_hash")
    parser.add_argument("--protocol", default="auto",
                        choices=["auto", "cctp", "relay", "mayan", "wormhole", "debridge", "socket"])
    parser.add_argument("--destination", help="Optional EVM destination hash for CCTP pairing")
    args = parser.parse_args()
    try:
        print(json.dumps(aggregate_bridge(args.tx_hash, protocol=args.protocol, destination=args.destination), indent=2))
    except (OSError, ValueError, RuntimeError) as err:
        parser.exit(1, f"{err}\n")
