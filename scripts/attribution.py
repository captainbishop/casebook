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
LOADERS = {*LEGACY_LOADERS, LOADER_V4, NATIVE_LOADER, UPGRADEABLE_LOADER}
LABELS = {
    SOLANA_TRANSMITTER: ("Circle", "CCTP V2 MessageTransmitter", "program", CIRCLE_SOLANA),
    SOLANA_MESSENGER: ("Circle", "CCTP V2 TokenMessengerMinter", "program", CIRCLE_SOLANA),
    USDC: ("Circle", "Native USDC mint", "mint", "https://developers.circle.com/stablecoins/usdc-contract-addresses"),
    ORCA: ("Orca", "Whirlpools", "program", "https://github.com/orca-so/whirlpools#deployments"),
    TOKEN_2022: ("Solana Program", "Token-2022", "program",
                 "https://github.com/solana-program/token-2022/blob/8867f751c0f69367ba03af4f85510b5611989491/interface/src/lib.rs"),
}


def attribute_address(address, *, read=None):
    if not valid_key(address, 32):
        raise ValueError("Enter a valid Solana address.")
    result = {"address": address, "source": "https://explorer.solana.com/address/" + address}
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
    else:
        data = account["data"]
        parsed = data.get("parsed") if isinstance(data, dict) else None
        matches = account["owner"] == TOKEN and isinstance(parsed, dict) and parsed.get("type") == "mint"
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
