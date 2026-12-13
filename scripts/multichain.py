"""Multi-chain wallet, transaction, and explorer lookup across EVM, Bitcoin, Tron, and Solana.

Queries live public RPC/REST endpoints with optional API keys (ETHERSCAN_API_KEY, TRONGRID_API_KEY)
and automated EVM address-poisoning dust detection.
"""

import argparse
from datetime import datetime, timezone
import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from evidence import valid_key


EVM_CHAINS = {
    "ethereum": {
        "chain_id": 1, "symbol": "ETH", "decimals": 18,
        "rpc": "https://ethereum-rpc.publicnode.com",
        "blockscout": "https://eth.blockscout.com/api/v2",
        "explorer_addr": "https://etherscan.io/address/",
        "explorer_tx": "https://etherscan.io/tx/",
    },
    "arbitrum": {
        "chain_id": 42161, "symbol": "ETH", "decimals": 18,
        "rpc": "https://arb1.arbitrum.io/rpc",
        "blockscout": "https://arbitrum.blockscout.com/api/v2",
        "explorer_addr": "https://arbiscan.io/address/",
        "explorer_tx": "https://arbiscan.io/tx/",
    },
    "base": {
        "chain_id": 8453, "symbol": "ETH", "decimals": 18,
        "rpc": "https://mainnet.base.org",
        "blockscout": "https://base.blockscout.com/api/v2",
        "explorer_addr": "https://basescan.org/address/",
        "explorer_tx": "https://basescan.org/tx/",
    },
}

EVM_ADDR_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
EVM_TX_RE = re.compile(r"^0x[0-9a-fA-F]{64}$")
BTC_ADDR_RE = re.compile(r"^(?:bc1[a-z0-9]{25,87}|[13][a-km-zA-HJ-NP-Z1-9]{25,34})$")
BTC_TX_RE = re.compile(r"^[0-9a-fA-F]{64}$")
TRON_ADDR_RE = re.compile(r"^T[1-9A-HJ-NP-Za-km-z]{33}$")


def _get_json(url, *, headers=None, timeout=10):
    req_headers = {"User-Agent": "Casebook/0.1", "Accept": "application/json", **(headers or {})}
    req = Request(url, headers=req_headers)
    with urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def _evm_rpc(chain, method, params, *, rpc_fn=None):
    if rpc_fn is not None:
        return rpc_fn(chain, method, params)
    cfg = EVM_CHAINS[chain]
    url = os.environ.get(f"CASEBOOK_{chain.upper()}_RPC") or cfg["rpc"]
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode("utf-8")
    req = Request(url, data=payload, headers={"Content-Type": "application/json", "User-Agent": "Casebook/0.1"})
    with urlopen(req, timeout=10) as resp:
        body = json.load(resp)
    if "error" in body:
        raise RuntimeError(body["error"].get("message", "EVM RPC error"))
    return body["result"]


def detect_identifier(value, chain=None):
    """Classify an address or transaction hash across Solana, EVM, Bitcoin, and Tron."""
    raw = str(value or "").strip()
    if not raw:
        raise ValueError("Enter a wallet address or transaction hash.")
    preferred = (chain or "").strip().lower()
    if EVM_ADDR_RE.fullmatch(raw):
        return (preferred if preferred in EVM_CHAINS else "ethereum"), "address", raw
    if EVM_TX_RE.fullmatch(raw):
        return (preferred if preferred in EVM_CHAINS else "ethereum"), "tx", raw
    if TRON_ADDR_RE.fullmatch(raw):
        return "tron", "address", raw
    if BTC_ADDR_RE.fullmatch(raw):
        return "bitcoin", "address", raw
    if BTC_TX_RE.fullmatch(raw):
        return (preferred if preferred in ("bitcoin", "tron") else "bitcoin"), "tx", raw
    if valid_key(raw, 64):
        return "solana", "tx", raw
    if valid_key(raw, 32):
        return "solana", "address", raw
    raise ValueError("Unsupported identifier. Provide a Solana, EVM (0x), Bitcoin (bc1/1/3), or Tron (T...) address or tx hash.")


def flag_evm_poisoning(target_address, tx_rows):
    """Detect zero-value or dust inbound transfers from lookalike vanity addresses (address-poisoning traps)."""
    known_peers = set()
    for row in tx_rows:
        val_wei = int(row.get("value_wei") or 0)
        frm = (row.get("from") or "").lower()
        to = (row.get("to") or "").lower()
        if val_wei >= 10**15:  # >= 0.001 ETH real economic flow
            if frm and frm != target_address.lower():
                known_peers.add(frm)
            if to and to != target_address.lower():
                known_peers.add(to)

    flagged = []
    for row in tx_rows:
        val_wei = int(row.get("value_wei") or 0)
        frm = (row.get("from") or "").lower()
        to = (row.get("to") or "").lower()
        suspect = None
        if to == target_address.lower() and val_wei <= 10**11 and frm not in known_peers:  # <= 1e-7 ETH dust
            for peer in known_peers:
                if frm[:6] == peer[:6] and frm[-4:] == peer[-4:] and frm != peer:
                    suspect = {"reason": "lookalike_vanity_dust", "mimics": peer}
                    break
            if suspect is None and val_wei == 0 and frm != target_address.lower():
                suspect = {"reason": "zero_value_inbound_candidate", "mimics": None}
        row["poisoning_flag"] = suspect
        if suspect and suspect["reason"] == "lookalike_vanity_dust":
            flagged.append({"tx": row.get("hash"), "spoof_address": row.get("from"), "mimics": suspect["mimics"]})
    return flagged


def inspect_evm_address(address, chain="ethereum", *, rpc_fn=None, fetch_fn=None, limit=15):
    if chain not in EVM_CHAINS:
        raise ValueError(f"Unsupported EVM chain: {chain}")
    if not EVM_ADDR_RE.fullmatch(address):
        raise ValueError("Enter a valid 0x EVM address.")
    cfg = EVM_CHAINS[chain]
    fetch = fetch_fn or _get_json
    bal_hex = _evm_rpc(chain, "eth_getBalance", [address, "finalized"], rpc_fn=rpc_fn)
    nonce_hex = _evm_rpc(chain, "eth_getTransactionCount", [address, "finalized"], rpc_fn=rpc_fn)
    code_hex = _evm_rpc(chain, "eth_getCode", [address, "finalized"], rpc_fn=rpc_fn)
    block_hex = _evm_rpc(chain, "eth_blockNumber", [], rpc_fn=rpc_fn)
    bal_wei = int(bal_hex, 16)
    is_contract = bool(code_hex and code_hex not in ("0x", "0x0"))

    txs, tokens, contract_name, explorer_note = [], [], None, None
    bs_ok = True
    try:
        info = fetch(f"{cfg['blockscout']}/addresses/{address}") if fetch_fn else _get_json(f"{cfg['blockscout']}/addresses/{address}", timeout=5)
        if isinstance(info, dict):
            contract_name = info.get("name")
    except (HTTPError, URLError, OSError, ValueError) as err:
        bs_ok = False
        explorer_note = f"Blockscout metadata timed out or unavailable ({err}); RPC balance & nonce are live."

    if bs_ok:
        try:
            tx_resp = fetch(f"{cfg['blockscout']}/addresses/{address}/transactions") if fetch_fn else _get_json(f"{cfg['blockscout']}/addresses/{address}/transactions", timeout=5)
            for item in (tx_resp.get("items") or [])[:limit]:
                txs.append({
                    "hash": item.get("hash"),
                    "block": item.get("block_number"),
                    "timestamp": item.get("timestamp"),
                    "status": item.get("status"),
                    "method": item.get("method"),
                    "from": (item.get("from") or {}).get("hash"),
                    "to": (item.get("to") or {}).get("hash"),
                    "to_name": (item.get("to") or {}).get("name"),
                    "value_wei": str(item.get("value") or "0"),
                    "value_native": round(int(item.get("value") or 0) / 1e18, 8),
                    "source": cfg["explorer_tx"] + str(item.get("hash") or ""),
                })
        except (HTTPError, URLError, OSError, ValueError) as err:
            bs_ok = False
            explorer_note = f"Blockscout transaction list unavailable ({err})."

    if not txs and not bs_ok:
        es_key = os.environ.get("ETHERSCAN_API_KEY", "").strip()
        if es_key:
            try:
                qs = urlencode({
                    "chainid": cfg["chain_id"], "module": "account", "action": "txlist",
                    "address": address, "page": 1, "offset": limit, "sort": "desc", "apikey": es_key,
                })
                es_resp = fetch(f"https://api.etherscan.io/v2/api?{qs}")
                for item in (es_resp.get("result") or [])[:limit] if isinstance(es_resp.get("result"), list) else []:
                    txs.append({
                        "hash": item.get("hash"), "block": int(item.get("blockNumber") or 0),
                        "timestamp": datetime.fromtimestamp(int(item.get("timeStamp") or 0), tz=timezone.utc).isoformat(),
                        "status": "ok" if item.get("isError") == "0" else "error",
                        "method": item.get("functionName") or None,
                        "from": item.get("from"), "to": item.get("to"), "to_name": None,
                        "value_wei": str(item.get("value") or "0"),
                        "value_native": round(int(item.get("value") or 0) / 1e18, 8),
                        "source": cfg["explorer_tx"] + str(item.get("hash") or ""),
                    })
            except Exception as es_err:
                explorer_note = f"{explorer_note} Etherscan fallback: {es_err}"

    if bs_ok:
        try:
            tok_resp = fetch(f"{cfg['blockscout']}/addresses/{address}/token-balances") if fetch_fn else _get_json(f"{cfg['blockscout']}/addresses/{address}/token-balances", timeout=5)
            if isinstance(tok_resp, list):
                for tb in tok_resp[:20]:
                    tk = tb.get("token") or {}
                    dec = int(tk.get("decimals") or 0) if str(tk.get("decimals") or "").isdigit() else 0
                    raw_val = str(tb.get("value") or "0")
                    tokens.append({
                        "symbol": tk.get("symbol") or "ERC20",
                        "name": tk.get("name"),
                        "address": tk.get("address_hash") or tk.get("address"),
                        "type": tk.get("type"),
                        "decimals": dec,
                        "balance_atomic": raw_val,
                        "balance": round(int(raw_val) / (10 ** dec), 6) if raw_val.isdigit() and dec <= 18 else raw_val,
                    })
        except (HTTPError, URLError, OSError, ValueError):
            pass

    poisoning_alerts = flag_evm_poisoning(address, txs)
    return {
        "chain": chain, "chain_id": cfg["chain_id"], "kind": "address", "address": address,
        "symbol": cfg["symbol"], "finalized_block": int(block_hex, 16),
        "balance_atomic": str(bal_wei), "balance_native": round(bal_wei / 1e18, 8),
        "nonce": int(nonce_hex, 16), "is_contract": is_contract, "contract_name": contract_name,
        "tokens": tokens, "transactions": txs, "poisoning_alerts": poisoning_alerts,
        "explorer_note": explorer_note,
        "sources": {
            "explorer": cfg["explorer_addr"] + address,
            "blockscout": f"{cfg['blockscout'].removesuffix('/api/v2')}/address/{address}",
        },
    }


def inspect_evm_tx(tx_hash, chain="ethereum", *, rpc_fn=None, fetch_fn=None):
    if chain not in EVM_CHAINS:
        raise ValueError(f"Unsupported EVM chain: {chain}")
    if not EVM_TX_RE.fullmatch(tx_hash):
        raise ValueError("Enter a valid 0x 64-hex EVM transaction hash.")
    cfg = EVM_CHAINS[chain]
    fetch = fetch_fn or _get_json
    tx = _evm_rpc(chain, "eth_getTransactionByHash", [tx_hash], rpc_fn=rpc_fn)
    receipt = _evm_rpc(chain, "eth_getTransactionReceipt", [tx_hash], rpc_fn=rpc_fn)
    if not tx and not receipt:
        raise LookupError(f"Transaction {tx_hash} not found on {chain}.")
    val_wei = int((tx or {}).get("value") or "0x0", 16)
    block_num = int((receipt or tx or {}).get("blockNumber") or "0x0", 16)
    status = "ok" if (receipt or {}).get("status") == "0x1" else ("reverted" if (receipt or {}).get("status") == "0x0" else "pending")

    token_transfers, method, timestamp = [], None, None
    try:
        bs_tx = fetch(f"{cfg['blockscout']}/transactions/{tx_hash}")
        method = bs_tx.get("method")
        timestamp = bs_tx.get("timestamp")
        bs_tok = fetch(f"{cfg['blockscout']}/transactions/{tx_hash}/token-transfers")
        for it in (bs_tok.get("items") or [])[:25]:
            tk = it.get("token") or {}
            tot = it.get("total") or {}
            token_transfers.append({
                "from": (it.get("from") or {}).get("hash"),
                "to": (it.get("to") or {}).get("hash"),
                "token": tk.get("symbol") or tk.get("address_hash"),
                "token_address": tk.get("address_hash"),
                "decimals": int(tot.get("decimals") or tk.get("decimals") or 0),
                "amount_atomic": str(tot.get("value") or "0"),
            })
    except (HTTPError, URLError, OSError, ValueError):
        pass

    return {
        "chain": chain, "chain_id": cfg["chain_id"], "kind": "tx", "hash": tx_hash,
        "block": block_num, "timestamp": timestamp, "status": status, "method": method,
        "from": (tx or receipt or {}).get("from"), "to": (tx or receipt or {}).get("to"),
        "value_wei": str(val_wei), "value_native": round(val_wei / 1e18, 8),
        "gas_used": int((receipt or {}).get("gasUsed") or "0x0", 16),
        "log_count": len((receipt or {}).get("logs") or []),
        "token_transfers": token_transfers,
        "sources": {
            "explorer": cfg["explorer_tx"] + tx_hash,
            "blockscout": f"{cfg['blockscout'].removesuffix('/api/v2')}/tx/{tx_hash}",
        },
    }


def inspect_bitcoin_address(address, *, fetch_fn=None, limit=15):
    if not BTC_ADDR_RE.fullmatch(address):
        raise ValueError("Enter a valid Bitcoin address (bc1..., 1..., or 3...).")
    fetch = fetch_fn or _get_json
    bases = ["https://mempool.space/api", "https://blockstream.info/api"]
    info, txs_raw, provider = None, [], None
    last_err = None
    for base in bases:
        try:
            info = fetch(f"{base}/address/{address}")
            txs_raw = fetch(f"{base}/address/{address}/txs")
            provider = base
            break
        except (HTTPError, URLError, OSError, ValueError) as err:
            last_err = err
    if info is None:
        raise RuntimeError(f"Bitcoin explorer providers unavailable: {last_err}")

    cs = info.get("chain_stats") or {}
    ms = info.get("mempool_stats") or {}
    confirmed_sats = int(cs.get("funded_txo_sum", 0)) - int(cs.get("spent_txo_sum", 0))
    mempool_sats = int(ms.get("funded_txo_sum", 0)) - int(ms.get("spent_txo_sum", 0))
    txs = []
    for tx in (txs_raw or [])[:limit]:
        st = tx.get("status") or {}
        in_val = sum(int((vin.get("prevout") or {}).get("value", 0)) for vin in tx.get("vin", [])
                     if (vin.get("prevout") or {}).get("scriptpubkey_address") == address)
        out_val = sum(int(vout.get("value", 0)) for vout in tx.get("vout", [])
                      if vout.get("scriptpubkey_address") == address)
        txs.append({
            "hash": tx.get("txid"),
            "confirmed": bool(st.get("confirmed")),
            "block": st.get("block_height"),
            "timestamp": datetime.fromtimestamp(st["block_time"], tz=timezone.utc).isoformat() if st.get("block_time") else None,
            "fee_sats": tx.get("fee"),
            "net_sats": out_val - in_val,
            "net_btc": round((out_val - in_val) / 1e8, 8),
            "inputs": len(tx.get("vin", [])), "outputs": len(tx.get("vout", [])),
            "source": f"https://mempool.space/tx/{tx.get('txid')}",
        })
    return {
        "chain": "bitcoin", "kind": "address", "address": address, "symbol": "BTC",
        "provider": provider,
        "balance_atomic": str(confirmed_sats), "balance_native": round(confirmed_sats / 1e8, 8),
        "mempool_delta_sats": mempool_sats,
        "tx_count": int(cs.get("tx_count", 0)) + int(ms.get("tx_count", 0)),
        "funded_sats_total": int(cs.get("funded_txo_sum", 0)),
        "spent_sats_total": int(cs.get("spent_txo_sum", 0)),
        "transactions": txs,
        "sources": {
            "mempool": f"https://mempool.space/address/{address}",
        },
    }


def inspect_bitcoin_tx(txid, *, fetch_fn=None):
    if not BTC_TX_RE.fullmatch(txid):
        raise ValueError("Enter a valid 64-hex Bitcoin transaction ID.")
    fetch = fetch_fn or _get_json
    tx = None
    last_err = None
    for base in ("https://mempool.space/api", "https://blockstream.info/api"):
        try:
            tx = fetch(f"{base}/tx/{txid}")
            break
        except (HTTPError, URLError, OSError, ValueError) as err:
            last_err = err
    if tx is None:
        raise RuntimeError(f"Bitcoin transaction lookup failed: {last_err}")
    st = tx.get("status") or {}
    return {
        "chain": "bitcoin", "kind": "tx", "hash": txid,
        "confirmed": bool(st.get("confirmed")), "block": st.get("block_height"),
        "timestamp": datetime.fromtimestamp(st["block_time"], tz=timezone.utc).isoformat() if st.get("block_time") else None,
        "fee_sats": tx.get("fee"), "size_bytes": tx.get("size"),
        "inputs": [
            {"address": (v.get("prevout") or {}).get("scriptpubkey_address"),
             "sats": (v.get("prevout") or {}).get("value")}
            for v in (tx.get("vin") or [])[:20]
        ],
        "outputs": [
            {"address": v.get("scriptpubkey_address"), "sats": v.get("value")}
            for v in (tx.get("vout") or [])[:20]
        ],
        "sources": {
            "mempool": f"https://mempool.space/tx/{txid}",
        },
    }


def inspect_tron_address(address, *, fetch_fn=None, limit=15):
    if not TRON_ADDR_RE.fullmatch(address):
        raise ValueError("Enter a valid Base58 Tron address (T...).")
    fetch = fetch_fn or _get_json
    headers = {}
    api_key = os.environ.get("TRONGRID_API_KEY", "").strip()
    if api_key:
        headers["TRON-PRO-API-KEY"] = api_key
    acct_resp = fetch(f"https://api.trongrid.io/v1/accounts/{address}", headers=headers)
    rows = acct_resp.get("data") or []
    acct = rows[0] if rows else {}
    bal_sun = int(acct.get("balance") or 0)
    trc20 = []
    for entry in acct.get("trc20") or []:
        if isinstance(entry, dict):
            for contract, amount in entry.items():
                trc20.append({"contract": contract, "balance_atomic": str(amount)})
    txs = []
    try:
        tx_resp = fetch(f"https://api.trongrid.io/v1/accounts/{address}/transactions/trc20?limit={limit}", headers=headers)
        for item in (tx_resp.get("data") or [])[:limit]:
            tk = item.get("token_info") or {}
            dec = int(tk.get("decimals") or 6)
            raw_val = str(item.get("value") or "0")
            txs.append({
                "hash": item.get("transaction_id"),
                "timestamp": datetime.fromtimestamp(int(item.get("block_timestamp") or 0) / 1000, tz=timezone.utc).isoformat() if item.get("block_timestamp") else None,
                "from": item.get("from"), "to": item.get("to"),
                "token": tk.get("symbol") or tk.get("address"),
                "amount_atomic": raw_val,
                "amount": round(int(raw_val) / (10 ** dec), 6) if raw_val.isdigit() else raw_val,
                "source": f"https://tronscan.org/#/transaction/{item.get('transaction_id')}",
            })
    except (HTTPError, URLError, OSError, ValueError):
        pass
    return {
        "chain": "tron", "kind": "address", "address": address, "symbol": "TRX",
        "balance_atomic": str(bal_sun), "balance_native": round(bal_sun / 1e6, 6),
        "trc20_tokens": trc20[:20], "transactions": txs,
        "sources": {
            "tronscan": f"https://tronscan.org/#/address/{address}",
        },
    }


def inspect_multichain(identifier, chain=None, *, rpc_fn=None, fetch_fn=None, limit=15):
    detected_chain, kind, cleaned = detect_identifier(identifier, chain)
    if detected_chain in EVM_CHAINS:
        if kind == "tx":
            return inspect_evm_tx(cleaned, detected_chain, rpc_fn=rpc_fn, fetch_fn=fetch_fn)
        return inspect_evm_address(cleaned, detected_chain, rpc_fn=rpc_fn, fetch_fn=fetch_fn, limit=limit)
    if detected_chain == "bitcoin":
        if kind == "tx":
            return inspect_bitcoin_tx(cleaned, fetch_fn=fetch_fn)
        return inspect_bitcoin_address(cleaned, fetch_fn=fetch_fn, limit=limit)
    if detected_chain == "tron":
        if kind == "address":
            return inspect_tron_address(cleaned, fetch_fn=fetch_fn, limit=limit)
        raise ValueError("Tron transaction lookup requires an address lookup or TronScan URL.")
    # Solana falls back cleanly to Casebook's native Solana engines
    if kind == "tx":
        from solana_trace import trace_transaction
        return {"chain": "solana", "kind": "tx", "trace": trace_transaction(cleaned)}
    from portfolio import portfolio
    return {"chain": "solana", "kind": "address", "portfolio": portfolio(cleaned, quote_limit=30, positions=False)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("identifier", help="Wallet address or tx hash (EVM, Bitcoin, Tron, or Solana)")
    parser.add_argument("--chain", choices=["ethereum", "arbitrum", "base", "bitcoin", "tron", "solana"])
    args = parser.parse_args()
    try:
        print(json.dumps(inspect_multichain(args.identifier, args.chain), indent=2))
    except (OSError, ValueError, RuntimeError, LookupError) as err:
        parser.exit(1, f"{err}\n")
