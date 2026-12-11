"""Reconstruct a finalized Solana transaction and study the programs it invokes."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import sqlite3

from evidence import native_balance_totals, rpc, valid_key
from programs import inspect_program
from solana_idl import decode_instruction
from verification import verify_receipt_balances


def load_transaction(signature, encoding, read):
    data = read("getTransaction", [signature, {
        "encoding": encoding, "commitment": "finalized", "maxSupportedTransactionVersion": 1,
    }])
    if data is None:
        raise LookupError("This finalized transaction is unavailable from the RPC provider.")
    transaction = data.get("transaction") or {}
    if not transaction.get("signatures") or transaction["signatures"][0] != signature or type(data.get("slot")) is not int:
        raise RuntimeError("The provider returned a different transaction or omitted its slot.")
    return data, transaction["message"], data.get("meta") or {}


def resolve_accounts(message, meta):
    keys, header = message["accountKeys"], message["header"]
    signed = header["numRequiredSignatures"]
    writable_signed = signed - header["numReadonlySignedAccounts"]
    writable_unsigned = len(keys) - header["numReadonlyUnsignedAccounts"]
    accounts = [{
        "index": index, "address": key, "origin": "transaction",
        "signer": index < signed, "writable": index < writable_signed or signed <= index < writable_unsigned,
    } for index, key in enumerate(keys)]

    resolved = meta.get("loadedAddresses") or {}
    lookups = message.get("addressTableLookups") or []
    for access in ("writable", "readonly"):
        refs = [(lookup["accountKey"], index) for lookup in lookups for index in lookup.get(access + "Indexes", [])]
        addresses = resolved.get(access) or []
        if refs and len(refs) != len(addresses):
            addresses = [None] * len(refs)
        for index, address in enumerate(addresses):
            row = {"index": len(accounts), "address": address, "origin": "lookup_table",
                   "signer": False, "writable": access == "writable"}
            if index < len(refs):
                row.update(table=refs[index][0], table_index=refs[index][1])
            accounts.append(row)
    return accounts


def numbered_instructions(message, meta):
    groups = {group["index"]: group["instructions"] for group in meta.get("innerInstructions") or []}
    for index, outer in enumerate(message["instructions"]):
        path = str(index)
        yield path, None, 1, outer
        stack = {1: path}
        for order, inner in enumerate(groups.get(index, [])):
            path = f"{index}.{order}"
            depth = inner.get("stackHeight")
            if type(depth) is not int or depth < 2:
                yield path, None, None, inner
                stack = {1: str(index)}
                continue
            yield path, stack.get(depth - 1), depth, inner
            stack = {height: ancestor for height, ancestor in stack.items() if height < depth}
            stack[depth] = path


def get_account(accounts, index):
    if type(index) is int and 0 <= index < len(accounts):
        return accounts[index]
    return {"index": index, "address": None, "origin": "unresolved", "signer": None, "writable": None}


def read_rpc_labels(signature, raw, read):
    try:
        parsed, message, meta = load_transaction(signature, "jsonParsed", read)
        if parsed["slot"] != raw["slot"] or meta.get("err") != (raw.get("meta") or {}).get("err"):
            raise RuntimeError("The parsed and raw receipts disagree.")
    except (LookupError, RuntimeError, OSError) as error:
        return {}, str(error)
    return {(path, row.get("programId")): row["parsed"]
            for path, _, _, row in numbered_instructions(message, meta) if "parsed" in row}, None


def token_balances(rows):
    indexed = {}
    for row in rows or []:
        quantity = row.get("uiTokenAmount") or {}
        amount = quantity.get("amount")
        if (type(row.get("accountIndex")) is int and valid_key(row.get("mint"), 32)
                and isinstance(amount, str) and amount.isascii() and amount.isdecimal() and len(amount) <= 20):
            indexed[row["accountIndex"], row["mint"]] = (amount, row.get("owner"), row.get("programId"), quantity.get("decimals"))
    return indexed


def balance_changes(meta, accounts, totals):
    native = []
    if totals:
        for index, (before, after) in enumerate(zip(meta["preBalances"], meta["postBalances"], strict=True)):
            if before != after:
                native.append({"index": index, "address": accounts[index]["address"],
                               "before_lamports": str(before), "after_lamports": str(after),
                               "delta_lamports": str(after - before)})
    previous = token_balances(meta.get("preTokenBalances"))
    current = token_balances(meta.get("postTokenBalances"))
    tokens = []
    for index, mint in sorted(previous.keys() | current.keys()):
        opening = previous.get((index, mint))
        closing = current.get((index, mint))
        if opening == closing:
            continue
        before, owner_before, program_before, decimals_before = opening or (None,) * 4
        after, owner_after, program_after, decimals_after = closing or (None,) * 4
        delta = str(int(after) - int(before)) if before is not None and after is not None else None
        tokens.append({
            "index": index, "address": get_account(accounts, index)["address"], "mint": mint,
            "before_atomic": before, "after_atomic": after, "delta_atomic": delta,
            "owner_before": owner_before, "owner_after": owner_after,
            "program_before": program_before, "program_after": program_after,
            "decimals_before": decimals_before, "decimals_after": decimals_after,
        })
    return {"native": native, "tokens": tokens}


def interface_for_slot(profile, slot):
    if profile["revision"] == "older_snapshot" or profile["context_slot"] < slot:
        return "deployment_snapshot_too_old"
    deployment = profile["deployment"]
    if deployment["slot"] is not None:
        if slot < deployment["slot"]:
            return "receipt_predates_deployment"
        if slot == deployment["slot"]:
            return "receipt_shares_deployment_slot"
    if deployment["state"] == "retracted":
        return "deployment_retracted"
    return profile["interface"]["status"]


def trace_transaction(signature, program=None, *, read=None, store=None):
    if not valid_key(signature, 64):
        raise ValueError("Enter a valid Solana transaction signature.")
    if program is not None and not valid_key(program, 32):
        raise ValueError("Enter a valid Solana program address.")
    read = read or rpc
    raw, message, meta = load_transaction(signature, "json", read)
    accounts = resolve_accounts(message, meta)
    labels, label_error = read_rpc_labels(signature, raw, read)
    instructions = []
    for path, parent, depth, instruction in numbered_instructions(message, meta):
        program_index = instruction["programIdIndex"]
        address = get_account(accounts, program_index)["address"]
        instructions.append({
            "path": path, "parent": parent, "stack_height": depth, "program_index": program_index,
            "origin": "message" if "." not in path else "recorded_cpi",
            "program": address, "accounts": [get_account(accounts, index) for index in instruction.get("accounts", [])],
            "data_base58": instruction.get("data"), "rpc_parsed": labels.get((path, address)), "decoded": None,
        })
    invoked = list(dict.fromkeys(row["program"] for row in instructions if row["program"]))
    if program is not None and program not in invoked:
        raise ValueError("The selected program is absent from the resolved transaction instructions.")

    def study(address):
        try:
            profile = inspect_program(address, read=read, store=store)
            return {**profile, "trace_interface": interface_for_slot(profile, raw["slot"])}
        except (LookupError, ValueError, RuntimeError, OSError, sqlite3.Error) as error:
            return {"program": address, "source": "https://explorer.solana.com/address/" + address,
                    "trace_interface": "unavailable", "reason": str(error)}

    targets = [program] if program else invoked
    with ThreadPoolExecutor(max_workers=3) as workers:
        profiles = dict(zip(targets, workers.map(study, targets), strict=True))
    for row in instructions:
        profile = profiles.get(row["program"], {})
        if profile.get("trace_interface") == "published":
            row["decoded"] = decode_instruction(row["data_base58"], row["accounts"], row["program"], profile["interface"])
    for profile in profiles.values():
        if "interface" in profile:
            profile["interface"] = {key: value for key, value in profile["interface"].items() if key != "definition"}

    balances = native_balance_totals(meta, len(accounts))
    return {
        "signature": signature, "source": "https://explorer.solana.com/tx/" + signature,
        "slot": raw["slot"], "time": raw.get("blockTime"), "transaction_version": raw.get("version"),
        "success": meta["err"] is None if "err" in meta else None, "transaction_error": meta.get("err"),
        "fee_lamports": str(meta["fee"]) if type(meta.get("fee")) is int else None,
        "accounts": accounts, "instructions": instructions, "invoked_programs": invoked, "programs": profiles,
        "balance_changes": balance_changes(meta, accounts, balances), "balance_totals": balances,
        "balance_check": verify_receipt_balances({"balance_totals": balances}),
        "logs": meta.get("logMessages"),
        "coverage": {
            "lookup_addresses": "incomplete" if any(a["address"] is None for a in accounts) else "resolved",
            "inner_instructions": "recorded" if isinstance(meta.get("innerInstructions"), list) else "unavailable",
            "stack_heights": "incomplete" if any(row["origin"] == "recorded_cpi" and row["parent"] is None
                                                for row in instructions) else "recorded",
            "token_balances": "recorded" if all(isinstance(meta.get(key), list)
                                                for key in ("preTokenBalances", "postTokenBalances")) else "partial",
            "rpc_instruction_labels": "unavailable" if label_error else "available",
            "rpc_instruction_label_error": label_error,
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("signature")
    parser.add_argument("--program", help="Limit interface discovery to this program.")
    args = parser.parse_args()
    try:
        print(json.dumps(trace_transaction(args.signature, args.program), indent=2, ensure_ascii=True, allow_nan=False))
    except (LookupError, ValueError, RuntimeError, OSError, sqlite3.Error) as error:
        parser.exit(1, f"{error}\n")
