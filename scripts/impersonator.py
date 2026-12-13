"""Read-only wallet delegate, close-authority, position, and transaction simulation inspector.

Inspects any Solana or EVM wallet without signing keys:
- Audits active SPL / Token-2022 delegates, external close authorities, and frozen accounts
- Pulls live lending / liquidity snapshots
- Runs Solana simulateTransaction dry-runs
"""

import argparse
import base64
import json

from evidence import rpc, valid_key
from multichain import EVM_ADDR_RE, inspect_evm_address
from wallet import kamino_positions


TOKEN_CLASSIC = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022 = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"


def inspect_view_as(address, *, chain=None, read=None, include_positions=True):
    """Build a read-only delegate and wallet state audit for a Solana or EVM address."""
    raw = str(address or "").strip()
    if EVM_ADDR_RE.fullmatch(raw):
        evm_chain = chain if chain in ("ethereum", "arbitrum", "base") else "ethereum"
        evm = inspect_evm_address(raw, evm_chain)
        return {
            "mode": "read_only_audit",
            "chain": evm_chain,
            "address": raw,
            "balance_native": evm["balance_native"],
            "symbol": evm["symbol"],
            "is_contract": evm["is_contract"],
            "contract_name": evm["contract_name"],
            "tokens_count": len(evm["tokens"]),
            "tokens": evm["tokens"][:20],
            "poisoning_alerts": evm["poisoning_alerts"],
            "session_links": {
                "explorer": evm["sources"]["explorer"],
                "blockscout": evm["sources"]["blockscout"],
            },
            "safety_note": "Inspects public on-chain state and allowances without signing capability.",
        }

    if not valid_key(raw, 32):
        raise ValueError("Enter a valid 32-byte Solana address or 0x EVM address.")

    call = read or rpc
    bal_resp = call("getBalance", [raw, {"commitment": "finalized"}])
    slot = bal_resp["context"]["slot"]
    lamports = int(bal_resp["value"])

    delegates = []
    close_authorities = []
    frozen_accounts = []
    token_count = 0
    for prog_name, prog_id in (("SPL Token", TOKEN_CLASSIC), ("Token-2022", TOKEN_2022)):
        try:
            resp = call("getTokenAccountsByOwner", [raw, {"programId": prog_id},
                                                    {"encoding": "jsonParsed", "commitment": "finalized"}])
            for item in resp.get("value") or []:
                token_count += 1
                pubkey = item.get("pubkey")
                info = (((item.get("account") or {}).get("data") or {}).get("parsed") or {}).get("info") or {}
                mint = info.get("mint")
                if info.get("delegate"):
                    delegated_amt = info.get("delegatedAmount") or {}
                    delegates.append({
                        "token_account": pubkey, "mint": mint, "program": prog_name,
                        "delegate": info["delegate"],
                        "delegated_ui": delegated_amt.get("uiAmountString"),
                        "delegated_atomic": delegated_amt.get("amount"),
                    })
                if info.get("closeAuthority") and info.get("closeAuthority") != raw:
                    close_authorities.append({
                        "token_account": pubkey, "mint": mint, "program": prog_name,
                        "close_authority": info["closeAuthority"],
                    })
                if info.get("state") == "frozen":
                    frozen_accounts.append({"token_account": pubkey, "mint": mint, "program": prog_name})
        except Exception:
            pass

    kamino = None
    if include_positions:
        try:
            kamino = kamino_positions(raw)
        except Exception as err:
            kamino = {"status": "unavailable", "error": str(err)}

    return {
        "mode": "read_only_audit",
        "chain": "solana",
        "address": raw,
        "observed_slot": slot,
        "sol_balance": round(lamports / 1e9, 9),
        "lamports": str(lamports),
        "token_accounts_scanned": token_count,
        "active_delegates": delegates,
        "external_close_authorities": close_authorities,
        "frozen_token_accounts": frozen_accounts,
        "kamino_positions": kamino,
        "session_links": {
            "solana_explorer": f"https://explorer.solana.com/address/{raw}",
        },
        "safety_note": "Inspects SPL delegates, close authorities, and DeFi state without signing keys.",
    }


def simulate_solana_tx(tx_base64, *, read=None):
    """Dry-run a base64-encoded Solana transaction via RPC simulateTransaction (sigVerify=false, read-only)."""
    raw = str(tx_base64 or "").strip()
    if not raw or len(raw) > 4096:
        raise ValueError("Provide a base64-encoded Solana transaction (max 4,096 chars).")
    try:
        base64.b64decode(raw, validate=True)
    except Exception:
        raise ValueError("Transaction payload must be valid base64.") from None
    result = (read or rpc)("simulateTransaction", [raw, {
        "encoding": "base64", "sigVerify": False, "replaceRecentBlockhash": True, "commitment": "finalized",
    }])
    val = result.get("value") or {}
    return {
        "slot": (result.get("context") or {}).get("slot"),
        "err": val.get("err"),
        "success": val.get("err") is None,
        "units_consumed": val.get("unitsConsumed"),
        "logs": (val.get("logs") or [])[:60],
        "return_data": val.get("returnData"),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("address")
    parser.add_argument("--chain")
    args = parser.parse_args()
    try:
        print(json.dumps(inspect_view_as(args.address, chain=args.chain), indent=2))
    except (OSError, ValueError, RuntimeError) as err:
        parser.exit(1, f"{err}\n")
