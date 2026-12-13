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
}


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
    elif kind == "account":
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
