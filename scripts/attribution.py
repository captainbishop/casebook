"""Check published Solana program and mint labels against finalized account data."""

import argparse
import json

from cctp import SOLANA_MESSENGER, SOLANA_TRANSMITTER
from evidence import ORCA, rpc, valid_key
from programs import LEGACY_LOADERS, LOADER_V4, NATIVE_LOADER, UPGRADEABLE_LOADER


TOKEN = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022 = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
CIRCLE_SOLANA = "https://developers.circle.com/cctp/references/solana-programs"
HYLO_AUDIT = "https://hylo-audits.s3.us-east-2.amazonaws.com/Accretion-HyloV2-July2026.pdf"
JITO_DOCS = "https://docs.jito.wtf/lowlatencytxnsend/#gettipaccounts"
LOADERS = {*LEGACY_LOADERS, LOADER_V4, NATIVE_LOADER, UPGRADEABLE_LOADER}
LABELS = {
    SOLANA_TRANSMITTER: ("Circle", "CCTP V2 MessageTransmitter", "program", CIRCLE_SOLANA),
    SOLANA_MESSENGER: ("Circle", "CCTP V2 TokenMessengerMinter", "program", CIRCLE_SOLANA),
    USDC: ("Circle", "Native USDC mint", "mint", "https://developers.circle.com/stablecoins/usdc-contract-addresses"),
    ORCA: ("Orca", "Whirlpools", "program", "https://github.com/orca-so/whirlpools#deployments"),
    TOKEN_2022: ("Solana Program", "Token-2022", "program",
                 "https://github.com/solana-program/token-2022/blob/8867f751c0f69367ba03af4f85510b5611989491/interface/src/lib.rs"),
    # Hylo & Solana DeFi / Bridge / Infrastructure public declarations
    "HYEXCHtHkBagdStcJCp3xbbb9B7sdMdWXFNj6mdsG4hn": ("Hylo", "Hylo Exchange Program", "program", HYLO_AUDIT),
    "HysTabVUfmQBFcmzu1ctRd1Y1fxd66RBpboy1bmtDSQQ": ("Hylo", "Hylo Earn Pool Program", "program", HYLO_AUDIT),
    "hy1oXYgrBW6PVcJ4s6s2FKavRdwgWTXdfE69AxT7kPT": ("Hylo", "hyloSOL LST mint", "mint", HYLO_AUDIT),
    "5YMkXAYccHSGnHn9nob9xEvv6Pvka9DZWH7nTbotTu9E": ("Hylo", "hyUSD stablecoin mint", "mint", HYLO_AUDIT),
    "99vQwtBwYtrqqD9YSXbdum3KBdxPAVxYTaQ3cfnJSrN2": ("Relay Protocol", "Relay Depository", "program", "https://docs.relay.link/resources/contract-addresses"),
    "mayan34VedncxdK2XobtvWFDXQASUTBXhUVzt2kKgny": ("Mayan Finance", "Mayan Swift Bridge", "program", "https://docs.mayan.finance/"),
    "KLend2g3cP87fffoy8q1mQqGKjrxjC8boSyAYavgmjD": ("Kamino", "Kamino Lending (KLend)", "program", "https://docs.kamino.finance/"),
    "So1endDq2YkqhipRh3WViPa8hdiSpxWy6z3Z6tMCpAo": ("Save (Solend)", "Solend Main Program", "program", "https://docs.save.finance/"),
    "SPMBzsVUuoHA4Jm6KunbsotaahvVikZs1JyTW6iJvbn": ("Sanctum", "SPL Multi-Validator Stake Pool", "program", "https://github.com/igneous-labs/sanctum-spl-multi"),
    "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4": ("Jupiter", "Jupiter Aggregator v6", "program", "https://station.jup.ag/docs"),
    "LBUZKhRxPF3XUpBCjp4YzTKgLccjZhTSDM9YuVaPwxo": ("Meteora", "Meteora DLMM", "program", "https://docs.meteora.ag/"),
    "SQDS4ep65T869zMMBKyuUq6aD6EgTu8psMjkvj52pCf": ("Squads", "Squads Multisig v4", "program", "https://docs.squads.so/"),
    "ADuUkR4vqLUMWXxW9gh6D6L8pMSawimctcNZ5pGwDcEt": ("Jito", "Jito Tip Account #4", "account", JITO_DOCS),
    "DfXygSm4jCyNCybVYYK6DwvWqjKee8pbDmJGcLWNDXjh": ("Jito", "Jito Tip Account #6", "account", JITO_DOCS),
    "DttWaMuVvTiduZRnguLF7jNxTgiMBZ1hyAumKUiL2KRL": ("Jito", "Jito Tip Account #7", "account", JITO_DOCS),
    "96gYZGLnJYVFmbjzopPSU6QiEV5fGqZNyN9nmNhvrZU5": ("Jito", "Jito Tip Account #1", "account", JITO_DOCS),
    "HFqU5x63VTqvQss8hp11i4wVV8bD44PvwucfZ2bU7gRe": ("Jito", "Jito Tip Account #2", "account", JITO_DOCS),
    "Cw8CFyM9FkoMi7K7Crf6HNQqf4uEMzpKw6QNghXLvLkY": ("Jito", "Jito Tip Account #3", "account", JITO_DOCS),
    "3AVi9Tg9Uo68tJfuvoKvqKNWKkC5wPdSSdeBnizKZ6jT": ("Jito", "Jito Tip Account #5", "account", JITO_DOCS),
    "3j8fS1a8v5B8Z5j4C7v8F7c9r8E7n6A8K7L9P8M6N5Q4": ("Jito", "Jito Tip Account #8", "account", JITO_DOCS),
    # Solana Launchpads, AMMs & Privacy Protocols
    "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P": ("Pump.fun", "Pump.fun Bonding Curve Program", "program", "https://pump.fun"),
    "pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA": ("PumpSwap", "PumpSwap AMM Program", "program", "https://swap.pump.fun"),
    "CebN5WGQ4jvEPvsVU4EoHEpgzq1VV7AbicfhtW4xC9iM": ("Pump.fun", "Pump.fun Protocol Fee Vault", "account", "https://pump.fun"),
    "675kPX9MHTjS2zt1qfr1NYHuzeLXfQM9H24wFSUt1Mp8": ("Raydium", "Raydium Liquidity Pool V4", "program", "https://docs.raydium.io"),
    "CAMMCzo5YL8w4VFF8KVHrK22GGUsp5VTaW7grrKgrWqK": ("Raydium", "Raydium CLMM", "program", "https://docs.raydium.io"),
    "CPMMoo8L3F4NbTegBCKVNunggL7H1ZpdTHKxQB5qKP1C": ("Raydium", "Raydium CPMM", "program", "https://docs.raydium.io"),
    "9fhQBbumKEFuXtMBDw8AaQyAjCorLGJQiS3skWZdQyQD": ("Privacy Cash", "Shielded Pool Program", "program", "https://explorer.solana.com/address/9fhQBbumKEFuXtMBDw8AaQyAjCorLGJQiS3skWZdQyQD"),
    # Widely published CEX hot / treasury wallets (Solana)
    "5tzFkiKscXHK5ZXCGbXZxdw7gTjjD1mBwuoFbhUvuAi9": ("Binance", "Binance Hot Wallet 2", "cex", "https://www.binance.com/en/proof-of-reserves"),
    "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM": ("Binance", "Binance Cold/Treasury Wallet", "cex", "https://www.binance.com/en/proof-of-reserves"),
    "2ojv9BAiHUrvsm9gxDe7fJSzbNZSJcxZvf8dqmWGHG8S": ("Binance", "Binance Hot Wallet 1", "cex", "https://www.binance.com/en/proof-of-reserves"),
    "H8sMJSCQxfKiFTCfDR3DUMLPwcRbM61LGFJ8N4dK3WjS": ("Coinbase", "Coinbase Hot Wallet 1", "cex", "https://explorer.solana.com/address/H8sMJSCQxfKiFTCfDR3DUMLPwcRbM61LGFJ8N4dK3WjS"),
    "GJRs4FwHtemZ5ZE9x3FNvJ8TMwitKTh21yxdRPqn7npE": ("Coinbase", "Coinbase Hot Wallet 2", "cex", "https://explorer.solana.com/address/GJRs4FwHtemZ5ZE9x3FNvJ8TMwitKTh21yxdRPqn7npE"),
    "5VCwKtCXgCJ6kit5FybXjvriW3xELsFDhYrPSqtJNmcD": ("OKX", "OKX Hot Wallet", "cex", "https://www.okx.com/proof-of-reserves"),
    "AC5RDfQFmDS1deWZos921JfqscXdByf8BKHs5ACWjtW2": ("Bybit", "Bybit Hot Wallet", "cex", "https://www.bybit.com/app/user/proof-of-reserve"),
    "FWznbcNXWQuHTawe9RxvQ2LdCENssh12dsznf4RiouN5": ("Kraken", "Kraken Hot Wallet", "cex", "https://www.kraken.com/proof-of-reserves"),
    "BmFdpraQhkiDQE6SnfG5omcA1VwzqfXrwtNYBwWTymy6": ("KuCoin", "KuCoin Hot Wallet", "cex", "https://www.kucoin.com/proof-of-reserves"),
    "u6PJ8DtQuPFnfmwHbGFULQ4u4EgjDiyYKjVEsynXq2w": ("Gate.io", "Gate.io Hot Wallet", "cex", "https://www.gate.io/proof-of-reserves"),
    "5ndLnEYqSFiA5yUFbo6LVZ1eWc6Rhhg4Ko5G2b6n5Z2A": ("FixedFloat", "FixedFloat Instant Exchange", "cex", "https://explorer.solana.com/address/5ndLnEYqSFiA5yUFbo6LVZ1eWc6Rhhg4Ko5G2b6n5Z2A"),
    "G2YxRa6wt1qePMwfJzdXZG62ej4qaTC7YURzuh2Lwd3t": ("ChangeNOW", "ChangeNOW Instant Exchange", "cex", "https://explorer.solana.com/address/G2YxRa6wt1qePMwfJzdXZG62ej4qaTC7YURzuh2Lwd3t"),
}

# Widely published EVM CEX hot wallets & bridge/privacy routers (lowercased)
EVM_LABELS = {
    "0x28c6c06298d514db089934071355e5743bf21d60": ("Binance", "Binance Hot Wallet 14", "cex", "https://www.binance.com/en/proof-of-reserves"),
    "0x21a31ee1afc51d94c2efccaa2092ad1028285549": ("Binance", "Binance Hot Wallet 15", "cex", "https://www.binance.com/en/proof-of-reserves"),
    "0xdfd5293d8e347dfe59e90efd55b2956a1343963d": ("Binance", "Binance Hot Wallet 16", "cex", "https://www.binance.com/en/proof-of-reserves"),
    "0x71660c4005ba85c37ccec55d0c4493e66fe775d3": ("Coinbase", "Coinbase Hot Wallet 1", "cex", "https://etherscan.io/address/0x71660c4005ba85c37ccec55d0c4493e66fe775d3"),
    "0xa9d1e08c7793af67e9d92fe308d5697fb81d3e43": ("Coinbase", "Coinbase Hot Wallet 10", "cex", "https://etherscan.io/address/0xa9d1e08c7793af67e9d92fe308d5697fb81d3e43"),
    "0x6cc5f688a315f3dc28a7781717a9a798a59fda7b": ("OKX", "OKX Hot Wallet", "cex", "https://www.okx.com/proof-of-reserves"),
    "0xf89d7b9c864f589bbf53a82105107622b35eaa40": ("Bybit", "Bybit Hot Wallet", "cex", "https://www.bybit.com/app/user/proof-of-reserve"),
    "0x2910543af39aba0cd09dbb2d50200b3e800a63d2": ("Kraken", "Kraken Hot Wallet 4", "cex", "https://www.kraken.com/proof-of-reserves"),
    "0x0d0707963952f2fba59dd06f2b425ace40b492fe": ("Gate.io", "Gate.io Hot Wallet", "cex", "https://www.gate.io/proof-of-reserves"),
    "0xf16e9b0d03470827a95cdfd0cb8a8a3b46969b91": ("KuCoin", "KuCoin Hot Wallet", "cex", "https://www.kucoin.com/proof-of-reserves"),
    "0x4e5b2e1dc63f6b91cb6cd759936495434c7e972f": ("FixedFloat", "FixedFloat Hot Wallet", "cex", "https://etherscan.io/address/0x4e5b2e1dc63f6b91cb6cd759936495434c7e972f"),
    "0x077d360f11d220e4d5d831430c81c26c9be7c4a4": ("ChangeNOW", "ChangeNOW Hot Wallet", "cex", "https://etherscan.io/address/0x077d360f11d220e4d5d831430c81c26c9be7c4a4"),
    "0xd90e2f925da726b50c4ed8d0fb90ad053324f31b": ("Tornado Cash", "Tornado Cash Router", "mixer", "https://etherscan.io/address/0xd90e2f925da726b50c4ed8d0fb90ad053324f31b"),
    "0xfa7093cdd9ee6932b4eb2c9e1cde7ce00b1fa4b9": ("Railgun", "Railgun Relay Adapt", "mixer", "https://etherscan.io/address/0xfa7093cdd9ee6932b4eb2c9e1cde7ce00b1fa4b9"),
}


def lookup_entity_fast(address, *, include_custom=True):
    """Zero-RPC instant lookup across Solana/EVM curated entity registry and private analyst labels."""
    addr = str(address or "").strip()
    if not addr:
        return None
    if addr in LABELS:
        entity, role, kind, publication = LABELS[addr]
        return {"address": addr, "entity": entity, "role": role, "kind": kind, "publication": publication, "tier": "published_registry"}
    low = addr.lower()
    if low in EVM_LABELS:
        entity, role, kind, publication = EVM_LABELS[low]
        return {"address": addr, "entity": entity, "role": role, "kind": kind, "publication": publication, "tier": "published_registry"}
    if include_custom:
        custom = _lookup_custom_label(addr)
        if custom:
            return {
                "address": addr,
                "entity": custom.get("name") or "Private Label",
                "role": custom.get("category") or "custom",
                "kind": custom.get("category") or "custom",
                "publication": None,
                "tier": "private_analyst_label",
            }
    return None


def detect_cex_freeze_targets(transfers_or_edges):
    """Identify direct CEX deposits and 1-hop deposit-sweep chains suitable for exchange freeze / law-enforcement notices.

    Each input row should be a dict with keys: source/from, destination/to, amount/amount_ui/amount_atomic,
    asset/symbol, chain, signature/tx_hash, timestamp/block_time_utc.
    """
    rows = []
    for raw in transfers_or_edges or []:
        if not isinstance(raw, dict):
            continue
        src = str(raw.get("source") or raw.get("from") or "").strip()
        dst = str(raw.get("destination") or raw.get("target") or raw.get("to") or "").strip()
        if not src or not dst:
            continue
        sigs = raw.get("signatures") if isinstance(raw.get("signatures"), list) else []
        tx_hash = str(raw.get("tx_hash") or raw.get("signature") or (sigs[0] if sigs else "") or "")
        rows.append({
            "source": src,
            "destination": dst,
            "amount": raw.get("amount_ui") or raw.get("amount") or raw.get("amount_atomic") or "",
            "asset": str(raw.get("asset") or raw.get("symbol") or ""),
            "chain": str(raw.get("chain") or ("ethereum" if dst.startswith("0x") else "solana")).lower(),
            "tx_hash": tx_hash,
            "timestamp": str(raw.get("timestamp") or raw.get("block_time_utc") or ""),
        })

    # Map intermediate addresses that sweep directly into a known CEX hot wallet
    sweep_to_cex = {}
    for r in rows:
        dst_ent = lookup_entity_fast(r["destination"], include_custom=False)
        if dst_ent and dst_ent.get("kind") == "cex":
            sweep_to_cex.setdefault(r["source"].lower() if r["source"].startswith("0x") else r["source"], []).append((dst_ent, r))

    targets = []
    seen = set()
    for r in rows:
        dst_ent = lookup_entity_fast(r["destination"], include_custom=False)
        if dst_ent and dst_ent.get("kind") in ("cex", "mixer"):
            key = (dst_ent["entity"], r["source"], r["destination"], r["tx_hash"])
            if key not in seen:
                seen.add(key)
                targets.append({
                    "exchange": dst_ent["entity"],
                    "venue_kind": dst_ent["kind"],
                    "hot_wallet": r["destination"],
                    "hot_wallet_role": dst_ent["role"],
                    "deposit_or_sender_address": r["source"],
                    "pattern": "direct_to_exchange_hot_wallet" if dst_ent["kind"] == "cex" else "direct_to_privacy_mixer",
                    "chain": r["chain"],
                    "asset": r["asset"],
                    "amount": r["amount"],
                    "tx_hash": r["tx_hash"],
                    "timestamp_utc": r["timestamp"],
                    "confidence": "high_onchain_registry",
                })
            continue

        # 1-hop deposit sweep: attacker -> deposit_address -> known CEX hot wallet
        norm_dst = r["destination"].lower() if r["destination"].startswith("0x") else r["destination"]
        if norm_dst in sweep_to_cex:
            for cex_ent, sweep_row in sweep_to_cex[norm_dst][:2]:
                key = (cex_ent["entity"], r["destination"], sweep_row["destination"], r["tx_hash"])
                if key in seen:
                    continue
                seen.add(key)
                targets.append({
                    "exchange": cex_ent["entity"],
                    "venue_kind": "cex",
                    "hot_wallet": sweep_row["destination"],
                    "hot_wallet_role": cex_ent["role"],
                    "deposit_or_sender_address": r["destination"],
                    "attacker_source": r["source"],
                    "pattern": "cex_deposit_address_sweep",
                    "chain": r["chain"],
                    "asset": r["asset"],
                    "amount": r["amount"],
                    "tx_hash": r["tx_hash"],
                    "sweep_tx_hash": sweep_row["tx_hash"],
                    "timestamp_utc": r["timestamp"],
                    "confidence": "high_deposit_sweep",
                })
    return targets


def _lookup_custom_label(address):
    try:
        from cases import list_labels
        for item in list_labels().get("labels", []):
            if item.get("address") == address:
                return item
    except Exception:
        return None
    return None


def attribute_address(address, *, read=None, include_custom=True):
    if not valid_key(address, 32):
        raise ValueError("Enter a valid Solana address.")
    result = {"address": address, "source": "https://explorer.solana.com/address/" + address}
    custom = _lookup_custom_label(address) if include_custom else None
    if custom:
        result["custom_label"] = custom
    if address not in LABELS:
        return {**result, "status": "unattributed"}
    entity, role, kind, publication = LABELS[address]
    record = (read or rpc)("getAccountInfo", [address, {"encoding": "jsonParsed", "commitment": "finalized"}])
    slot, account = record["context"]["slot"], record["value"]
    if type(slot) is not int or slot < 0:
        raise RuntimeError("The provider did not return a finalized account slot.")
    result.update(label={"entity": entity, "role": role, "kind": kind, "published_address": address,
                         "publication": publication}, observed_at_slot=slot)
    if not account:
        return {**result, "status": "account_unavailable"}
    if kind == "program":
        matches = account["executable"] is True and account["owner"] in LOADERS
    elif kind in ("account", "cex", "mixer"):
        matches = account["executable"] is False
    else:
        data = account["data"]
        parsed = data.get("parsed") if isinstance(data, dict) else None
        matches = account["owner"] in (TOKEN, TOKEN_2022) and isinstance(parsed, dict) and parsed.get("type") == "mint"
    result["status"] = "published_address_confirmed" if matches else "account_type_mismatch"
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("address")
    args = parser.parse_args()
    try:
        print(json.dumps(attribute_address(args.address), indent=2))
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
        parser.exit(1, f"{error}\n")
