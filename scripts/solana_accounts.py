"""Inspect and decode live Solana accounts, Token-2022 extensions, and Anchor PDA state."""

import argparse
import base64
import json
import sqlite3

from evidence import SPL_PROGRAMS, STAKE, SYSTEM, rpc, valid_key
from programs import LEGACY_LOADERS, LOADER_V4, NATIVE_LOADER, UPGRADEABLE_LOADER, inspect_program
from solana_idl import decode_account


ALT_PROGRAM = "AddressLookupTab1e1111111111111111111111111"
VOTE_PROGRAM = "Vote111111111111111111111111111111111111111"
PARSED_OWNERS = {*SPL_PROGRAMS, STAKE, VOTE_PROGRAM, ALT_PROGRAM, UPGRADEABLE_LOADER}
LOADERS = {*LEGACY_LOADERS, LOADER_V4, NATIVE_LOADER, UPGRADEABLE_LOADER}
EXPLORER = "https://explorer.solana.com/address/"


def summarize_extensions(parsed):
    info = parsed.get("info") if isinstance(parsed, dict) else None
    raw_exts = info.get("extensions") if isinstance(info, dict) else None
    if not isinstance(raw_exts, list):
        return []
    return [
        {"extension": item.get("extension"), "state": item.get("state")}
        for item in raw_exts if isinstance(item, dict) and item.get("extension")
    ]


def summarize_parsed(owner, parsed):
    if not isinstance(parsed, dict):
        return None
    kind = parsed.get("type")
    info = parsed.get("info") if isinstance(parsed.get("info"), dict) else {}
    if owner in SPL_PROGRAMS and kind == "mint":
        return {
            "kind": "token_mint",
            "token_program": owner,
            "decimals": info.get("decimals"),
            "supply": info.get("supply"),
            "is_initialized": info.get("isInitialized"),
            "mint_authority": info.get("mintAuthority"),
            "freeze_authority": info.get("freezeAuthority"),
            "extensions": summarize_extensions(parsed),
        }
    if owner in SPL_PROGRAMS and kind == "account":
        token_amount = info.get("tokenAmount") if isinstance(info.get("tokenAmount"), dict) else {}
        return {
            "kind": "token_account",
            "token_program": owner,
            "mint": info.get("mint"),
            "owner": info.get("owner"),
            "state": info.get("state"),
            "atomic": token_amount.get("amount"),
            "decimals": token_amount.get("decimals"),
            "delegate": info.get("delegate"),
            "close_authority": info.get("closeAuthority"),
            "extensions": summarize_extensions(parsed),
        }
    if owner == ALT_PROGRAM and kind == "lookupTable":
        addresses = info.get("addresses") if isinstance(info.get("addresses"), list) else []
        return {
            "kind": "address_lookup_table",
            "authority": info.get("authority"),
            "deactivation_slot": info.get("deactivationSlot"),
            "last_extended_slot": info.get("lastExtendedSlot"),
            "address_count": len(addresses),
            "addresses_preview": addresses[:32],
        }
    if owner == STAKE:
        meta = info.get("meta") if isinstance(info.get("meta"), dict) else {}
        authorized = meta.get("authorized") if isinstance(meta.get("authorized"), dict) else {}
        delegation = (info.get("stake") or {}).get("delegation") if isinstance(info.get("stake"), dict) else {}
        return {
            "kind": "stake_account",
            "state": kind,
            "staker": authorized.get("staker"),
            "withdrawer": authorized.get("withdrawer"),
            "voter": delegation.get("voter") if isinstance(delegation, dict) else None,
            "delegated_lamports": delegation.get("stake") if isinstance(delegation, dict) else None,
        }
    if owner == UPGRADEABLE_LOADER:
        return {"kind": kind or "upgradeable_program_account", **info}
    return {"kind": kind or "parsed_account", "info": info}


def inspect_account(address, *, read=None, store=None):
    """Read finalized Solana account state and decode native, Token-2022, or Anchor PDA bytes."""
    if not valid_key(address, 32):
        raise ValueError("Enter a valid Solana account address.")
    read = read or rpc
    raw_resp = read("getAccountInfo", [address, {"encoding": "base64", "commitment": "finalized"}])
    if not isinstance(raw_resp, dict) or type((raw_resp.get("context") or {}).get("slot")) is not int:
        raise RuntimeError("The provider did not return a finalized account snapshot.")
    slot = raw_resp["context"]["slot"]
    value = raw_resp.get("value")
    if value is None:
        return {"address": address, "source": EXPLORER + address, "slot": slot, "exists": False}

    owner = value.get("owner")
    executable = bool(value.get("executable"))
    encoded = value.get("data")
    raw_bytes = b""
    if isinstance(encoded, list) and len(encoded) == 2 and encoded[1] == "base64":
        raw_bytes = base64.b64decode(encoded[0], validate=True)
    result = {
        "address": address, "source": EXPLORER + address, "slot": slot, "exists": True,
        "owner": owner, "executable": executable,
        "lamports": str(value.get("lamports", 0)), "data_length": len(raw_bytes),
        "parsed": None, "builtin": None, "decoded_account": None,
    }

    if owner in PARSED_OWNERS:
        try:
            parsed_resp = read("getAccountInfo", [address, {"encoding": "jsonParsed", "commitment": "finalized"}])
            pval = parsed_resp.get("value") if isinstance(parsed_resp, dict) else None
            pdata = pval.get("data") if isinstance(pval, dict) else None
            if isinstance(pdata, dict) and isinstance(pdata.get("parsed"), dict):
                result["parsed"] = pdata["parsed"]
                result["builtin"] = summarize_parsed(owner, pdata["parsed"])
        except (LookupError, RuntimeError, OSError, ValueError):
            pass
    elif not executable and owner and owner not in {SYSTEM, *LOADERS} and len(raw_bytes) >= 8:
        try:
            profile = inspect_program(owner, read=read, store=store)
            iface = profile.get("interface") or {}
            if iface.get("status") == "published":
                decoded = decode_account(raw_bytes, iface)
                if decoded is not None:
                    decoded["owner_program"] = owner
                    decoded["owner_deployment_slot"] = (profile.get("deployment") or {}).get("slot")
                    result["decoded_account"] = decoded
            else:
                result["decoded_account"] = {
                    "status": "interface_" + str(iface.get("status", "unavailable")),
                    "owner_program": owner,
                    "discriminator": raw_bytes[:8].hex(),
                }
        except (LookupError, RuntimeError, OSError, ValueError, sqlite3.Error) as error:
            result["decoded_account"] = {
                "status": "owner_lookup_unavailable", "owner_program": owner,
                "discriminator": raw_bytes[:8].hex(), "reason": str(error),
            }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("address")
    args = parser.parse_args()
    try:
        print(json.dumps(inspect_account(args.address), indent=2, ensure_ascii=True, allow_nan=False))
    except (LookupError, OSError, RuntimeError, ValueError, sqlite3.Error) as error:
        parser.exit(1, f"{error}\n")
