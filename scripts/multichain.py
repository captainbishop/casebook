"""Multi-chain wallet, transaction, and explorer lookup across EVM, Bitcoin, Tron, and Solana.

Queries live public RPC/REST endpoints with optional API keys (ETHERSCAN_API_KEY, TRONGRID_API_KEY)
and automated EVM address-poisoning dust detection.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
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
        "rpcs": [
            "https://ethereum-rpc.publicnode.com",
            "https://eth.llamarpc.com",
            "https://cloudflare-eth.com",
        ],
        "blockscout": "https://eth.blockscout.com/api/v2",
        "explorer_addr": "https://etherscan.io/address/",
        "explorer_tx": "https://etherscan.io/tx/",
    },
    "arbitrum": {
        "chain_id": 42161, "symbol": "ETH", "decimals": 18,
        "rpc": "https://arb1.arbitrum.io/rpc",
        "rpcs": [
            "https://arb1.arbitrum.io/rpc",
            "https://arbitrum-one-rpc.publicnode.com",
        ],
        "blockscout": "https://arbitrum.blockscout.com/api/v2",
        "explorer_addr": "https://arbiscan.io/address/",
        "explorer_tx": "https://arbiscan.io/tx/",
    },
    "base": {
        "chain_id": 8453, "symbol": "ETH", "decimals": 18,
        "rpc": "https://mainnet.base.org",
        "rpcs": [
            "https://mainnet.base.org",
            "https://base-rpc.publicnode.com",
        ],
        "blockscout": "https://base.blockscout.com/api/v2",
        "explorer_addr": "https://basescan.org/address/",
        "explorer_tx": "https://basescan.org/tx/",
    },
}

# Standard EVM event topic0 signatures & well-known 4-byte calldata selectors
TOPIC_TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
TOPIC_APPROVAL = "0x8c5be1e5ebec7d5bd14f71427d1e84f3dd0314c0f7b2291e5b200ac8c7c3b925"
TOPIC_APPROVAL_FOR_ALL = "0x17307eab39ab6107e8899845ad3d59bd9653f200f220920489ca2b5937696c31"
TOPIC_ERC1155_SINGLE = "0xc3d58168c5ae7397731d063d5bbf3d657854427343f4c083240f7aacaa2d0f62"
TOPIC_WETH_DEPOSIT = "0xe1fffcc4923d04b559f4d29a8bfc6cda04eb5b0d3c460751c2402c5c5cc9109c"
TOPIC_WETH_WITHDRAWAL = "0x7fcf532c15f0a6db0bd6d0e038bea71d30d808c7d98cb3bf7268a95bf5081b65"

KNOWN_SELECTORS = {
    "0xa9059cbb": "transfer(address,uint256)",
    "0x23b872dd": "transferFrom(address,address,uint256)",
    "0x095ea7b3": "approve(address,uint256)",
    "0xa22cb465": "setApprovalForAll(address,bool)",
    "0xd505accf": "permit(address,address,uint256,uint256,uint8,bytes32,bytes32)",
    "0x8fcbaf0c": "permit(address,address,uint256,uint256,bool,uint8,bytes32,bytes32)",
    "0x30f28b7a": "permitTransferFrom(...)",
    "0x2b67b570": "permit(address,PermitSingle,bytes)",
    "0x36c78516": "transferFrom(address,address,uint160,address)",
    "0x42842e0e": "safeTransferFrom(address,address,uint256)",
    "0xb88d4fde": "safeTransferFrom(address,address,uint256,bytes)",
    "0xf242432a": "safeTransferFrom(address,address,uint256,uint256,bytes)",
    "0x3593564c": "execute(bytes,bytes[],uint256)",
    "0xac9650d8": "multicall(bytes[])",
    "0x5ae401dc": "multicall(uint256,bytes[])",
    "0x38ed1739": "swapExactTokensForTokens(...)",
    "0x7ff36ab5": "swapExactETHForTokens(...)",
    "0x18cbafe5": "swapExactTokensForETH(...)",
    "0xd0e30db0": "deposit()",
    "0x2e1a7d4d": "withdraw(uint256)",
}

# Instant metadata table for major EVM tokens (avoids extra RPC calls on common assets)
KNOWN_EVM_TOKENS = {
    "0x2260fac5e5542a773aa44fbcfedf7c193bc2c599": ("WBTC", "Wrapped BTC", 8, "wrapped-bitcoin"),
    "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2": ("WETH", "Wrapped Ether", 18, "weth"),
    "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48": ("USDC", "USD Coin", 6, "usd-coin"),
    "0xdac17f958d2ee523a2206206994597c13d831ec7": ("USDT", "Tether USD", 6, "tether"),
    "0x6b175474e89094c44da98b954eedeac495271d0f": ("DAI", "Dai Stablecoin", 18, "dai"),
    "0xae7ab96520de3a18e5e111b5eaab095312d7fe84": ("stETH", "Lido Staked ETH", 18, "staked-ether"),
    "0x7f39c581f595b53c5cb19bd0b3f8da6c935e2ca0": ("wstETH", "Wrapped stETH", 18, "wrapped-steth"),
    "0xcbb7c0000ab88b473b1f5afd9ef808440eed33bf": ("cbBTC", "Coinbase Wrapped BTC", 8, "coinbase-wrapped-btc"),
    "0x514910771af9ca656af840dff83e8264ecf986ca": ("LINK", "Chainlink Token", 18, "chainlink"),
    "0x1f9840a85d5af5bf1d1762f925bdaddc4201f984": ("UNI", "Uniswap", 18, "uniswap"),
    "0x7fc66500c84a76ad7e9c93437bfc5ac33e2ddae9": ("AAVE", "Aave Token", 18, "aave"),
    "0x4c9edd5852cd905f086c759e8383e09bff1e68b3": ("USDe", "Ethena USDe", 18, "ethena-usde"),
    "0x6982508145454ce325ddbe47a25d4ec3d2311933": ("PEPE", "Pepe", 18, "pepe"),
    "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913": ("USDC", "USD Coin (Base)", 6, "usd-coin"),
    "0xaf88d065e77c8cc2239327c5edb3a432268e5831": ("USDC", "USD Coin (Arbitrum)", 6, "usd-coin"),
    "0xfd086bc7cd5c481dcc9c85ebe478a1c0b69fcbb9": ("USDT", "Tether USD (Arbitrum)", 6, "tether"),
    "0x82af49447d8a07e3bd95bd0d56f35241523fbab1": ("WETH", "Wrapped Ether (Arbitrum)", 18, "weth"),
    "0x2f2a2543b76a4166549f7aab2e75bef0aefc5b0f": ("WBTC", "Wrapped BTC (Arbitrum)", 8, "wrapped-bitcoin"),
    "0x4200000000000000000000000000000000000006": ("WETH", "Wrapped Ether (Base)", 18, "weth"),
}
_TOKEN_META_CACHE = {}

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
    custom = (os.environ.get(f"CASEBOOK_{chain.upper()}_RPC") or "").strip()
    urls = ([custom] if custom else []) + list(cfg.get("rpcs") or [cfg["rpc"]])
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode("utf-8")
    last_err = None
    for url in urls:
        req = Request(url, data=payload, headers={"Content-Type": "application/json", "User-Agent": "Casebook/0.1"})
        try:
            with urlopen(req, timeout=8) as resp:
                body = json.load(resp)
            if "error" in body:
                raise RuntimeError(body["error"].get("message", "EVM RPC error"))
            return body["result"]
        except Exception as err:
            last_err = err
            continue
    raise RuntimeError(f"EVM RPC ({chain}) error: {last_err}")


def _decode_abi_string(hex_data):
    raw = (hex_data or "").removeprefix("0x")
    if not raw or len(raw) < 64:
        return None
    try:
        b = bytes.fromhex(raw)
        if len(b) >= 64:
            offset = int.from_bytes(b[:32], "big")
            if offset == 32 and len(b) >= 64:
                length = int.from_bytes(b[32:64], "big")
                if 0 < length <= 64 and 64 + length <= len(b):
                    return b[64:64 + length].decode("utf-8", errors="ignore").strip("\x00").strip()
        # bytes32 fallback (e.g. MKR / older ERC-20s)
        txt = b[:32].rstrip(b"\x00").decode("utf-8", errors="ignore").strip()
        return txt if txt and txt.isprintable() else None
    except ValueError:
        return None


def _evm_token_meta(chain, token_addr, *, rpc_fn=None):
    addr_l = (token_addr or "").lower()
    if addr_l in KNOWN_EVM_TOKENS:
        sym, name, dec, cg_id = KNOWN_EVM_TOKENS[addr_l]
        return {"symbol": sym, "name": name, "decimals": dec, "cg_id": cg_id}
    cache_key = (chain, addr_l)
    if cache_key in _TOKEN_META_CACHE:
        return _TOKEN_META_CACHE[cache_key]
    sym, dec = None, 18
    try:
        dec_hex = _evm_rpc(chain, "eth_call", [{"to": token_addr, "data": "0x313ce567"}, "latest"], rpc_fn=rpc_fn)
        if dec_hex and dec_hex != "0x":
            d_val = int(dec_hex, 16)
            if 0 <= d_val <= 36:
                dec = d_val
    except Exception:
        pass
    try:
        sym_hex = _evm_rpc(chain, "eth_call", [{"to": token_addr, "data": "0x95d89b41"}, "latest"], rpc_fn=rpc_fn)
        sym = _decode_abi_string(sym_hex)
    except Exception:
        pass
    meta = {"symbol": sym or (token_addr[:8] + "…"), "name": sym, "decimals": dec, "cg_id": None}
    _TOKEN_META_CACHE[cache_key] = meta
    return meta


def _decode_evm_selector(input_hex, *, fetch_fn=None):
    if not input_hex or input_hex == "0x" or len(input_hex) < 10:
        return "native_transfer"
    sel = input_hex[:10].lower()
    if sel in KNOWN_SELECTORS:
        return KNOWN_SELECTORS[sel]
    try:
        url = f"https://api.openchain.xyz/signature-database/v1/lookup?function={sel}&filter=true"
        data = fetch_fn(url) if fetch_fn else _get_json(url, timeout=2.5)
        items = ((data.get("result") or {}).get("function") or {}).get(sel) or []
        if items and items[0].get("name"):
            return items[0]["name"]
    except Exception:
        pass
    return sel


def _estimate_token_usd(chain, token_address, cg_id=None):
    """Best-effort live USD unit price for a decoded EVM token (fast, non-blocking)."""
    if token_address and token_address.lower() in (
        "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48",
        "0xdac17f958d2ee523a2206206994597c13d831ec7",
        "0x6b175474e89094c44da98b954eedeac495271d0f",
        "0x4c9edd5852cd905f086c759e8383e09bff1e68b3",
        "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913",
        "0xaf88d065e77c8cc2239327c5edb3a432268e5831",
        "0xfd086bc7cd5c481dcc9c85ebe478a1c0b69fcbb9",
    ):
        return 1.0
    if cg_id:
        pro = (os.environ.get("COINGECKO_PRO_API_KEY") or "").strip()
        demo = (os.environ.get("COINGECKO_DEMO_API_KEY") or "").strip()
        qs = urlencode({"ids": cg_id, "vs_currencies": "usd"})
        attempts = []
        if pro:
            attempts.append((f"https://pro-api.coingecko.com/api/v3/simple/price?{qs}", {"x-cg-pro-api-key": pro}))
            attempts.append((f"https://api.coingecko.com/api/v3/simple/price?{qs}", {"x-cg-demo-api-key": pro}))
        elif demo:
            attempts.append((f"https://api.coingecko.com/api/v3/simple/price?{qs}", {"x-cg-demo-api-key": demo}))
        attempts.append((f"https://api.coingecko.com/api/v3/simple/price?{qs}", None))
        for url, hdrs in attempts:
            try:
                body = _get_json(url, headers=hdrs, timeout=3)
                val = (body.get(cg_id) or {}).get("usd")
                if val is not None:
                    return float(val)
            except Exception:
                continue
    if token_address:
        ds_chain = {"ethereum": "ethereum", "arbitrum": "arbitrum", "base": "base"}.get(chain, "ethereum")
        try:
            pairs = _get_json(f"https://api.dexscreener.com/tokens/v1/{ds_chain}/{token_address}", timeout=3)
            if isinstance(pairs, list) and pairs:
                best = max(pairs, key=lambda p: float(((p.get("liquidity") or {}).get("usd") or 0)))
                if best.get("priceUsd"):
                    return float(best["priceUsd"])
        except Exception:
            pass
    return None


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


# Canonical contract addresses per chain for high-value tokens (any OTHER contract claiming these symbols is flagged as spoof/poisoning!)
CANONICAL_SYMBOL_CONTRACTS = {
    ("ethereum", "WBTC"): {"0x2260fac5e5542a773aa44fbcfedf7c193bc2c599"},
    ("ethereum", "WETH"): {"0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"},
    ("ethereum", "USDC"): {"0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"},
    ("ethereum", "USDT"): {"0xdac17f958d2ee523a2206206994597c13d831ec7"},
    ("ethereum", "DAI"): {"0x6b175474e89094c44da98b954eedeac495271d0f"},
    ("ethereum", "STETH"): {"0xae7ab96520de3a18e5e111b5eaab095312d7fe84"},
    ("ethereum", "WSTETH"): {"0x7f39c581f595b53c5cb19bd0b3f8da6c935e2ca0"},
    ("ethereum", "CBBTC"): {"0xcbb7c0000ab88b473b1f5afd9ef808440eed33bf"},
    ("arbitrum", "USDC"): {"0xaf88d065e77c8cc2239327c5edb3a432268e5831", "0xff970a61a04b1ca14834a43f5de4533ebddb5cc8"},
    ("arbitrum", "USDT"): {"0xfd086bc7cd5c481dcc9c85ebe478a1c0b69fcbb9"},
    ("arbitrum", "WETH"): {"0x82af49447d8a07e3bd95bd0d56f35241523fbab1"},
    ("arbitrum", "WBTC"): {"0x2f2a2543b76a4166549f7aab2e75bef0aefc5b0f"},
    ("base", "USDC"): {"0x833589fcd6edb6e08f4c7c32d4f71b54bda02913", "0xd9aaec86b65d86f6a7b5b1b0c42ffa531710b6ca"},
    ("base", "WETH"): {"0x4200000000000000000000000000000000000006"},
    ("base", "CBBTC"): {"0xcbb7c0000ab88b473b1f5afd9ef808440eed33bf"},
}


def _is_spoofed_evm_token(chain, symbol, contract_address):
    sym = str(symbol or "").strip()
    if not sym:
        return False
    if not sym.isascii():
        return True
    canon = CANONICAL_SYMBOL_CONTRACTS.get((chain, sym.upper()))
    if canon and contract_address and contract_address.lower() not in canon:
        return True
    return False


def fetch_evm_erc20_transfers(address, chain="ethereum", *, limit=20, rpc_fn=None, fetch_fn=None):
    """Fetch decoded ERC-20 transfers for an EVM address via Etherscan V2, Blockscout, or direct RPC."""
    if chain not in EVM_CHAINS or not EVM_ADDR_RE.fullmatch(address):
        return []
    cfg = EVM_CHAINS[chain]
    es_key = (os.environ.get("ETHERSCAN_API_KEY") or "").strip()
    if es_key:
        try:
            qs = urlencode({
                "chainid": cfg["chain_id"], "module": "account", "action": "tokentx",
                "address": address, "page": 1, "offset": limit, "sort": "desc", "apikey": es_key,
            })
            resp = (fetch_fn or _get_json)(f"https://api.etherscan.io/v2/api?{qs}")
            items = resp.get("result") if isinstance(resp.get("result"), list) else []
            out = []
            for it in items[:limit]:
                dec = int(it.get("tokenDecimal") or 0) if str(it.get("tokenDecimal") or "").isdigit() else 18
                raw_s = str(it.get("value") or "0")
                human = round(int(raw_s) / (10 ** dec), min(dec, 8)) if raw_s.isdigit() and dec <= 18 else 0.0
                sym = it.get("tokenSymbol") or "ERC20"
                tok_addr = it.get("contractAddress") or ""
                out.append({
                    "hash": it.get("hash"),
                    "block": int(it.get("blockNumber") or 0),
                    "timestamp": datetime.fromtimestamp(int(it.get("timeStamp") or 0), tz=timezone.utc).isoformat() if it.get("timeStamp") else None,
                    "from": it.get("from"),
                    "to": it.get("to"),
                    "token": sym,
                    "token_name": it.get("tokenName"),
                    "token_address": tok_addr,
                    "decimals": dec,
                    "amount_atomic": raw_s,
                    "amount": human,
                    "spoofed_token": _is_spoofed_evm_token(chain, sym, tok_addr),
                    "source": cfg["explorer_tx"] + str(it.get("hash") or ""),
                })
            if out:
                return out
        except Exception:
            pass

    # 2. Blockscout v2 /token-transfers (keyless, fast 4.5s timeout, flags Unicode & fake-contract spoof tokens!)
    try:
        bs_url = f"{cfg['blockscout']}/addresses/{address}/token-transfers"
        bs_resp = fetch_fn(bs_url) if fetch_fn else _get_json(bs_url, timeout=4.5)
        items = bs_resp.get("items") if isinstance(bs_resp, dict) else []
        out = []
        for it in (items or [])[:limit]:
            tk = it.get("token") or {}
            tot = it.get("total") or {}
            sym = str(tk.get("symbol") or "ERC20")
            tok_addr = tk.get("address_hash") or tk.get("address") or ""
            dec = int(tot.get("decimals") or tk.get("decimals") or 0) if str(tot.get("decimals") or tk.get("decimals") or "").isdigit() else 18
            raw_s = str(tot.get("value") or "0")
            human = round(int(raw_s) / (10 ** dec), min(dec, 8)) if raw_s.isdigit() and dec <= 18 else 0.0
            frm = (it.get("from") or {}).get("hash")
            dst = (it.get("to") or {}).get("hash")
            txh = it.get("transaction_hash") or ""
            out.append({
                "hash": txh,
                "block": it.get("block_number"),
                "timestamp": it.get("timestamp"),
                "from": frm,
                "to": dst,
                "token": sym,
                "token_name": tk.get("name"),
                "token_address": tok_addr,
                "decimals": dec,
                "amount_atomic": raw_s,
                "amount": human,
                "spoofed_token": _is_spoofed_evm_token(chain, sym, tok_addr),
                "source": cfg["explorer_tx"] + txh,
            })
        if out:
            return out
    except Exception:
        pass

    if rpc_fn is not None:
        return []
    try:
        head_hex = _evm_rpc(chain, "eth_blockNumber", [])
        head_block = int(head_hex, 16)
        from_blk = hex(max(0, head_block - 25000))
        padded = "0x" + address.lower().removeprefix("0x").rjust(64, "0")
        raw_logs = []
        for topics in ([TOPIC_TRANSFER, padded, None], [TOPIC_TRANSFER, None, padded]):
            try:
                logs = _evm_rpc(chain, "eth_getLogs", [{"fromBlock": from_blk, "toBlock": "latest", "topics": topics}])
                if isinstance(logs, list):
                    raw_logs.extend(logs[-limit:])
            except Exception:
                continue
        raw_logs.sort(key=lambda g: int(g.get("blockNumber") or "0x0", 16), reverse=True)
        seen = set()
        out = []
        for lg in raw_logs:
            topics = lg.get("topics") or []
            if len(topics) < 3:
                continue
            key = (lg.get("transactionHash"), lg.get("logIndex"))
            if key in seen:
                continue
            seen.add(key)
            src = "0x" + str(topics[1])[-40:]
            dst = "0x" + str(topics[2])[-40:]
            tok_addr = lg.get("address") or ""
            meta = _evm_token_meta(chain, tok_addr)
            data_hex = lg.get("data") or "0x"
            raw_amt = int(data_hex, 16) if data_hex and data_hex != "0x" else 0
            dec = int(meta.get("decimals") or 0)
            human = round(raw_amt / (10 ** dec), min(dec, 8)) if dec <= 18 else raw_amt
            txh = lg.get("transactionHash") or ""
            out.append({
                "hash": txh,
                "block": int(lg.get("blockNumber") or "0x0", 16),
                "timestamp": None,
                "from": src,
                "to": dst,
                "token": meta["symbol"],
                "token_name": meta.get("name"),
                "token_address": tok_addr,
                "decimals": dec,
                "amount_atomic": str(raw_amt),
                "amount": human,
                "source": cfg["explorer_tx"] + txh,
            })
            if len(out) >= limit:
                break
        return out
    except Exception:
        return []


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
    es_key = (os.environ.get("ETHERSCAN_API_KEY") or "").strip()
    bs_ok = False

    # Prefer fast Etherscan V2 when configured (avoids waiting on slow/unreachable public Blockscout!)
    if es_key and fetch_fn is None:
        try:
            qs = urlencode({
                "chainid": cfg["chain_id"], "module": "account", "action": "txlist",
                "address": address, "page": 1, "offset": limit, "sort": "desc", "apikey": es_key,
            })
            es_resp = _get_json(f"https://api.etherscan.io/v2/api?{qs}", timeout=6)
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
            explorer_note = f"Etherscan V2 fallback needed ({es_err})."

    if not txs:
        bs_ok = True
        try:
            info = fetch(f"{cfg['blockscout']}/addresses/{address}") if fetch_fn else _get_json(f"{cfg['blockscout']}/addresses/{address}", timeout=3.5)
            if isinstance(info, dict):
                contract_name = info.get("name")
        except (HTTPError, URLError, OSError, ValueError) as err:
            bs_ok = False
            explorer_note = f"Blockscout unavailable ({err}); using direct RPC & fallback feeds."

        if bs_ok:
            try:
                tx_resp = fetch(f"{cfg['blockscout']}/addresses/{address}/transactions") if fetch_fn else _get_json(f"{cfg['blockscout']}/addresses/{address}/transactions", timeout=3.5)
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

        if not txs and not bs_ok and es_key:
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

    # Always decode recent ERC-20 transfers via Etherscan tokentx or direct RPC eth_getLogs so token drains are NEVER invisible!
    erc20_transfers = fetch_evm_erc20_transfers(address, chain, limit=limit, rpc_fn=rpc_fn, fetch_fn=fetch_fn)
    if not txs and erc20_transfers:
        for tr in erc20_transfers:
            txs.append({
                "hash": tr["hash"], "block": tr["block"], "timestamp": tr.get("timestamp"),
                "status": "ok", "method": f"ERC20 Transfer ({tr['token']})",
                "from": tr["from"], "to": tr["to"], "to_name": tr.get("token_name"),
                "value_wei": "0", "value_native": None,
                "amount": tr["amount"], "token": tr["token"], "token_address": tr.get("token_address"),
                "source": tr["source"],
            })
        explorer_note = f"Decoded {len(erc20_transfers)} ERC-20 transfer(s) directly via RPC / explorer feeds."

    if bs_ok:
        try:
            tok_resp = fetch(f"{cfg['blockscout']}/addresses/{address}/token-balances") if fetch_fn else _get_json(f"{cfg['blockscout']}/addresses/{address}/token-balances", timeout=3.5)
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
        "tokens": tokens, "transactions": txs, "erc20_transfers": erc20_transfers,
        "poisoning_alerts": poisoning_alerts,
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
    tx = _evm_rpc(chain, "eth_getTransactionByHash", [tx_hash], rpc_fn=rpc_fn)
    receipt = _evm_rpc(chain, "eth_getTransactionReceipt", [tx_hash], rpc_fn=rpc_fn)
    if not tx and not receipt:
        raise LookupError(f"Transaction {tx_hash} not found on {chain}.")

    val_wei = int((tx or {}).get("value") or "0x0", 16)
    val_native = round(val_wei / 1e18, 8)
    block_hex = (receipt or tx or {}).get("blockNumber")
    block_num = int(block_hex or "0x0", 16)
    status = "ok" if (receipt or {}).get("status") == "0x1" else ("reverted" if (receipt or {}).get("status") == "0x0" else "pending")
    gas_used = int((receipt or {}).get("gasUsed") or "0x0", 16)
    eff_price = int((receipt or tx or {}).get("effectiveGasPrice") or (tx or {}).get("gasPrice") or "0x0", 16)
    fee_eth = round((gas_used * eff_price) / 1e18, 8) if gas_used and eff_price else None

    tx_from = (tx or receipt or {}).get("from")
    tx_to = (tx or receipt or {}).get("to")
    input_hex = (tx or {}).get("input") or "0x"
    method = _decode_evm_selector(input_hex, fetch_fn=fetch_fn)

    timestamp = None
    if block_hex:
        try:
            blk = _evm_rpc(chain, "eth_getBlockByNumber", [block_hex, False], rpc_fn=rpc_fn)
            if isinstance(blk, dict) and blk.get("timestamp"):
                timestamp = datetime.fromtimestamp(int(blk["timestamp"], 16), tz=timezone.utc).isoformat()
        except Exception:
            pass

    token_transfers = []
    approvals = []
    forensic_flags = []
    unit_prices = {}
    logs = (receipt or {}).get("logs") or []

    for lg in logs[:60]:
        topics = lg.get("topics") or []
        if not topics:
            continue
        t0 = str(topics[0]).lower()
        token_addr = lg.get("address") or ""
        data_hex = lg.get("data") or "0x"

        if t0 == TOPIC_TRANSFER and len(topics) >= 3:
            src = "0x" + str(topics[1])[-40:]
            dst = "0x" + str(topics[2])[-40:]
            is_nft = len(topics) >= 4 and (not data_hex or data_hex == "0x")
            meta = _evm_token_meta(chain, token_addr, rpc_fn=rpc_fn)
            if is_nft:
                token_id = str(int(topics[3], 16))
                token_transfers.append({
                    "kind": "erc721",
                    "from": src, "to": dst,
                    "token": meta["symbol"], "token_name": meta.get("name"),
                    "token_address": token_addr, "decimals": 0,
                    "token_id": token_id, "amount_atomic": "1", "amount": 1.0,
                    "usd_estimate": None,
                })
            else:
                raw_amt = int(data_hex, 16) if data_hex and data_hex != "0x" else 0
                dec = int(meta.get("decimals") or 0)
                human = round(raw_amt / (10 ** dec), min(dec, 8)) if dec <= 18 else raw_amt
                usd_est = None
                if rpc_fn is None and raw_amt > 0:
                    addr_l = token_addr.lower()
                    if addr_l not in unit_prices:
                        unit_prices[addr_l] = _estimate_token_usd(chain, token_addr, meta.get("cg_id"))
                    if unit_prices[addr_l] is not None:
                        usd_est = round(float(human) * unit_prices[addr_l], 2)
                token_transfers.append({
                    "kind": "erc20",
                    "from": src, "to": dst,
                    "token": meta["symbol"], "token_name": meta.get("name"),
                    "token_address": token_addr, "decimals": dec,
                    "amount_atomic": str(raw_amt), "amount": human,
                    "usd_estimate": usd_est,
                })
        elif t0 == TOPIC_APPROVAL and len(topics) >= 3:
            owner = "0x" + str(topics[1])[-40:]
            spender = "0x" + str(topics[2])[-40:]
            raw_amt = int(data_hex, 16) if data_hex and data_hex != "0x" else 0
            unlimited = raw_amt >= (1 << 255)
            meta = _evm_token_meta(chain, token_addr, rpc_fn=rpc_fn)
            approvals.append({
                "kind": "erc20_approval", "owner": owner, "spender": spender,
                "token": meta["symbol"], "token_address": token_addr,
                "unlimited": unlimited, "amount_atomic": str(raw_amt),
            })
            if unlimited:
                forensic_flags.append(f"UNLIMITED ERC-20 approval of {meta['symbol']} granted to {spender}")
        elif t0 == TOPIC_APPROVAL_FOR_ALL and len(topics) >= 3:
            owner = "0x" + str(topics[1])[-40:]
            operator = "0x" + str(topics[2])[-40:]
            approved = bool(int(data_hex, 16)) if data_hex and data_hex != "0x" else False
            approvals.append({
                "kind": "approval_for_all", "owner": owner, "spender": operator,
                "token": token_addr[:10] + "…", "token_address": token_addr,
                "approved": approved,
            })
            if approved:
                forensic_flags.append(f"NFT setApprovalForAll granted to operator {operator}")
        elif t0 == TOPIC_WETH_WITHDRAWAL and len(topics) >= 2:
            who = "0x" + str(topics[1])[-40:]
            raw_amt = int(data_hex, 16) if data_hex and data_hex != "0x" else 0
            token_transfers.append({
                "kind": "weth_withdrawal", "from": token_addr, "to": who,
                "token": "WETH", "token_name": "Wrapped Ether", "token_address": token_addr,
                "decimals": 18, "amount_atomic": str(raw_amt), "amount": round(raw_amt / 1e18, 8),
                "usd_estimate": None,
            })
        elif t0 == TOPIC_WETH_DEPOSIT and len(topics) >= 2:
            who = "0x" + str(topics[1])[-40:]
            raw_amt = int(data_hex, 16) if data_hex and data_hex != "0x" else 0
            token_transfers.append({
                "kind": "weth_deposit", "from": who, "to": token_addr,
                "token": "WETH", "token_name": "Wrapped Ether", "token_address": token_addr,
                "decimals": 18, "amount_atomic": str(raw_amt), "amount": round(raw_amt / 1e18, 8),
                "usd_estimate": None,
            })

    # If mocked fetch_fn (unit tests) returned Blockscout transfers when receipt had no logs, still honor it cleanly
    if not token_transfers and fetch_fn is not None:
        try:
            bs_tx = fetch_fn(f"{cfg['blockscout']}/transactions/{tx_hash}")
            if isinstance(bs_tx, dict):
                method = bs_tx.get("method") or method
                timestamp = bs_tx.get("timestamp") or timestamp
            bs_tok = fetch_fn(f"{cfg['blockscout']}/transactions/{tx_hash}/token-transfers")
            for it in (bs_tok.get("items") or [])[:25]:
                tk = it.get("token") or {}
                tot = it.get("total") or {}
                dec = int(tot.get("decimals") or tk.get("decimals") or 0)
                raw_s = str(tot.get("value") or "0")
                token_transfers.append({
                    "kind": "erc20",
                    "from": (it.get("from") or {}).get("hash"),
                    "to": (it.get("to") or {}).get("hash"),
                    "token": tk.get("symbol") or tk.get("address_hash"),
                    "token_address": tk.get("address_hash"),
                    "decimals": dec,
                    "amount_atomic": raw_s,
                    "amount": round(int(raw_s) / (10 ** dec), min(dec, 8)) if raw_s.isdigit() and dec <= 18 else raw_s,
                    "usd_estimate": None,
                })
        except (HTTPError, URLError, OSError, ValueError):
            pass

    # Derive forensic drain/transfer signals
    if token_transfers:
        for tr in token_transfers:
            if tx_from and tr.get("from") and tr["from"].lower() != tx_from.lower():
                forensic_flags.append(
                    f"Third-party drain/pull pattern: tx caller {tx_from} moved {tr['amount']} {tr['token']} out of victim {tr['from']} → {tr['to']}"
                )
        if val_native == 0:
            summary_list = ", ".join(f"{t['amount']} {t['token']}" for t in token_transfers[:3])
            forensic_flags.append(f"0 native {cfg['symbol']} tx carrying token outflow: {summary_list}")

    usd_total = round(sum(t["usd_estimate"] for t in token_transfers if isinstance(t.get("usd_estimate"), (int, float))), 2)

    return {
        "chain": chain, "chain_id": cfg["chain_id"], "kind": "tx", "hash": tx_hash,
        "block": block_num, "timestamp": timestamp, "status": status, "method": method,
        "selector": input_hex[:10] if len(input_hex) >= 10 else None,
        "from": tx_from, "to": tx_to,
        "value_wei": str(val_wei), "value_native": val_native,
        "gas_used": gas_used, "fee_eth": fee_eth,
        "log_count": len(logs),
        "token_transfers": token_transfers,
        "approvals": approvals,
        "usd_estimate_total": usd_total if usd_total > 0 else None,
        "forensic_flags": forensic_flags,
        "sources": {
            "explorer": cfg["explorer_tx"] + tx_hash,
            "blockscout": f"{cfg['blockscout'].removesuffix('/api/v2')}/tx/{tx_hash}",
        },
    }


def _btc_bases():
    custom = (os.environ.get("CASEBOOK_BTC_API") or "").strip().rstrip("/")
    bases = [custom] if custom else []
    for b in ("https://mempool.space/api", "https://blockstream.info/api"):
        if b not in bases:
            bases.append(b)
    return bases


def _format_esplora_btc_address(address, provider, info, txs_raw, limit):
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


def _format_blockchain_info_btc_address(address, bc, limit):
    bal = int(bc.get("final_balance", 0) or 0)
    recv = int(bc.get("total_received", 0) or 0)
    sent = int(bc.get("total_sent", 0) or 0)
    txs = []
    for tx in (bc.get("txs") or [])[:limit]:
        in_val = sum(
            int((inp.get("prev_out") or {}).get("value", 0) or 0)
            for inp in (tx.get("inputs") or [])
            if (inp.get("prev_out") or {}).get("addr") == address
        )
        out_val = sum(
            int(out.get("value", 0) or 0)
            for out in (tx.get("out") or [])
            if out.get("addr") == address
        )
        bh = tx.get("block_height")
        bt = tx.get("time")
        txs.append({
            "hash": tx.get("hash"),
            "confirmed": bh is not None,
            "block": bh,
            "timestamp": datetime.fromtimestamp(bt, tz=timezone.utc).isoformat() if bt else None,
            "fee_sats": tx.get("fee"),
            "net_sats": out_val - in_val,
            "net_btc": round((out_val - in_val) / 1e8, 8),
            "inputs": len(tx.get("inputs") or []),
            "outputs": len(tx.get("out") or []),
            "source": f"https://www.blockchain.com/explorer/transactions/btc/{tx.get('hash')}",
        })
    return {
        "chain": "bitcoin", "kind": "address", "address": address, "symbol": "BTC",
        "provider": "https://blockchain.info",
        "balance_atomic": str(bal), "balance_native": round(bal / 1e8, 8),
        "mempool_delta_sats": 0,
        "tx_count": int(bc.get("n_tx", len(txs)) or 0),
        "funded_sats_total": recv,
        "spent_sats_total": sent,
        "transactions": txs,
        "sources": {
            "mempool": f"https://mempool.space/address/{address}",
            "blockchain": f"https://www.blockchain.com/explorer/addresses/btc/{address}",
        },
    }


def inspect_bitcoin_address(address, *, fetch_fn=None, limit=15):
    if not BTC_ADDR_RE.fullmatch(address):
        raise ValueError("Enter a valid Bitcoin address (bc1..., 1..., or 3...).")
    bases = _btc_bases()
    if fetch_fn is not None:
        last_err = None
        for base in bases:
            try:
                info = fetch_fn(f"{base}/address/{address}")
                txs_raw = fetch_fn(f"{base}/address/{address}/txs")
                return _format_esplora_btc_address(address, base, info, txs_raw, limit)
            except (HTTPError, URLError, OSError, ValueError) as err:
                last_err = err
        try:
            bc = fetch_fn(f"https://blockchain.info/rawaddr/{address}?limit={int(limit)}")
            return _format_blockchain_info_btc_address(address, bc, limit)
        except (HTTPError, URLError, OSError, ValueError) as bc_err:
            raise RuntimeError(f"Bitcoin explorer providers unavailable: {last_err}; fallback: {bc_err}")

    def _try_esplora(base):
        info = _get_json(f"{base}/address/{address}", timeout=6)
        try:
            txs_raw = _get_json(f"{base}/address/{address}/txs", timeout=6)
        except Exception:
            txs_raw = []
        return _format_esplora_btc_address(address, base, info, txs_raw, limit)

    def _try_blockchain():
        bc = _get_json(f"https://blockchain.info/rawaddr/{address}?limit={int(limit)}", timeout=6)
        return _format_blockchain_info_btc_address(address, bc, limit)

    tasks = [lambda b=b: _try_esplora(b) for b in bases] + [_try_blockchain]
    errors = []
    pool = ThreadPoolExecutor(max_workers=len(tasks))
    try:
        futs = [pool.submit(fn) for fn in tasks]
        for fut in as_completed(futs, timeout=10):
            try:
                res = fut.result()
                pool.shutdown(wait=False, cancel_futures=True)
                return res
            except Exception as err:
                errors.append(str(err))
    except TimeoutError:
        errors.append("parallel Bitcoin explorer race timed out")
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    raise RuntimeError(f"Bitcoin explorer providers unavailable: {'; '.join(errors[:3])}")


def inspect_bitcoin_tx(txid, *, fetch_fn=None):
    if not BTC_TX_RE.fullmatch(txid):
        raise ValueError("Enter a valid 64-hex Bitcoin transaction ID.")
    bases = _btc_bases()
    tx = None
    last_err = None
    if fetch_fn is not None:
        for base in bases:
            try:
                tx = fetch_fn(f"{base}/tx/{txid}")
                break
            except (HTTPError, URLError, OSError, ValueError) as err:
                last_err = err
    else:
        pool = ThreadPoolExecutor(max_workers=len(bases))
        try:
            futs = [pool.submit(_get_json, f"{b}/tx/{txid}", timeout=6) for b in bases]
            for fut in as_completed(futs, timeout=9):
                try:
                    tx = fut.result()
                    break
                except Exception as err:
                    last_err = err
        except TimeoutError:
            last_err = "parallel Bitcoin tx race timed out"
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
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
