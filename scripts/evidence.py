"""Read finalized Solana receipts and bounded backward native-SOL paths."""

import argparse
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
RPC_URL = "https://api.mainnet-beta.solana.com"
RPC_RESPONSE_LIMIT = 24 * 1024 * 1024
SYSTEM = "11111111111111111111111111111111"
STAKE = "Stake11111111111111111111111111111111111111"
SPL_PROGRAMS = {"TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA", "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"}
REFERENCE = "ya1EoX4PYj6vh3h5iVnqpXrs1K4tB2u1xsYadxU27kbKzGgfNihLgek1qSU68ws3o4VYsngpGFw4HNGqfbKaoVv"
B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
ORCA = "whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc"
KLEND = "KLend2g3cP87fffoy8q1mQqGKjrxjC8boSyAYavgmjD"
INSTRUCTIONS = {
    ORCA: ("Orca Whirlpools", {
        "increase_liquidity": "Add liquidity", "increase_liquidity_v2": "Add liquidity",
        "increase_liquidity_by_token_amounts_v2": "Add liquidity",
        "decrease_liquidity": "Remove liquidity", "decrease_liquidity_v2": "Remove liquidity",
        "collect_fees": "Collect LP fees", "collect_fees_v2": "Collect LP fees",
        "swap": "Swap", "swap_v2": "Swap", "two_hop_swap": "Two-hop swap", "two_hop_swap_v2": "Two-hop swap",
        "open_position": "Open LP position", "open_position_with_token_extensions": "Open LP position",
        "close_position": "Close LP position", "close_position_with_token_extensions": "Close LP position",
    }),
    KLEND: ("Kamino Lend", {
        "deposit_reserve_liquidity_and_obligation_collateral": "Deposit collateral",
        "deposit_reserve_liquidity_and_obligation_collateral_v2": "Deposit collateral",
        "withdraw_obligation_collateral_and_redeem_reserve_collateral": "Withdraw collateral",
        "withdraw_obligation_collateral_and_redeem_reserve_collateral_v2": "Withdraw collateral",
        "borrow_obligation_liquidity": "Borrow", "borrow_obligation_liquidity_v2": "Borrow",
        "repay_obligation_liquidity": "Repay", "repay_obligation_liquidity_v2": "Repay",
        "liquidate_obligation_and_redeem_reserve_collateral": "Liquidate",
        "liquidate_obligation_and_redeem_reserve_collateral_v2": "Liquidate",
    }),
}
ACTION_PREFIXES = {
    program: {hashlib.sha256(("global:" + name).encode()).digest()[:8]: (venue, name, label)
              for name, label in names.items()} for program, (venue, names) in INSTRUCTIONS.items()
}


def protocol_action(path, instruction):
    program = instruction.get("programId")
    registry = ACTION_PREFIXES.get(program)
    data = instruction.get("data")
    if not registry or not isinstance(data, str) or not data or len(data) > 1800:
        return None
    number = 0
    for char in data:
        digit = B58.find(char)
        if digit == -1:
            return None
        number = number * 58 + digit
    raw = bytes(len(data) - len(data.lstrip("1"))) + number.to_bytes((number.bit_length() + 7) // 8, "big")
    match = registry.get(raw[:8])
    if match:
        venue, method, label = match
        return {"path": path, "program": program, "venue": venue, "instruction": method, "label": label}
    return None


def valid_key(value, size):
    if not isinstance(value, str) or not re.fullmatch(r"[1-9A-HJ-NP-Za-km-z]{32,88}", value):
        return False
    num = 0
    for character in value:
        num = num * 58 + B58.index(character)
    return len(value) - len(value.lstrip("1")) + (num.bit_length() + 7) // 8 == size


def rpc(method, params):
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    custom_url = (os.environ.get("CASEBOOK_SOLANA_RPC") or "").strip()
    active_url = custom_url or RPC_URL
    headers = {"Content-Type": "application/json", "User-Agent": "Casebook/0.1"}
    delays = (1.5, 3.0, 6.0)
    raw = None
    fell_back = False
    for attempt in range(len(delays) + 1):
        request = Request(active_url, data=payload, headers=headers)
        try:
            with urlopen(request, timeout=12) as response:
                raw = response.read(RPC_RESPONSE_LIMIT + 1)
            break
        except HTTPError as error:
            if error.code in (401, 403) and custom_url and not fell_back:
                active_url = RPC_URL
                fell_back = True
                continue
            if error.code in (429, 502, 503, 504) and attempt < len(delays):
                retry_after = error.headers.get("Retry-After") if error.headers else None
                wait = delays[attempt]
                if retry_after and retry_after.isdigit():
                    wait = min(max(float(retry_after), 1.0), 8.0)
                sleep(wait)
                continue
            raise
        except HTTPException as error:
            if attempt < len(delays):
                sleep(delays[attempt])
                continue
            raise RuntimeError("The Solana RPC response was interrupted.") from error
    if len(raw) > RPC_RESPONSE_LIMIT:
        raise RuntimeError("The Solana RPC response exceeded the local size limit.")
    try:
        body = json.loads(raw)
    except json.JSONDecodeError as error:
        raise RuntimeError("The Solana RPC returned an incomplete JSON response.") from error
    if "error" in body:
        raise RuntimeError(body["error"].get("message", "Solana RPC error"))
    return body.get("result")


def receipt(signature):
    if not valid_key(signature, 64):
        raise ValueError("Enter a valid Solana transaction signature.")
    data = rpc("getTransaction", [signature, {"encoding": "jsonParsed", "commitment": "finalized", "maxSupportedTransactionVersion": 1}])
    if not data:
        raise LookupError("This finalized receipt is unavailable from the RPC provider.")
    return parse_receipt(signature, data)


def native_balance_totals(meta, accounts):
    opening, closing, fee = meta.get("preBalances"), meta.get("postBalances"), meta.get("fee")
    if not accounts or not isinstance(opening, list) or not isinstance(closing, list):
        return None
    if len(opening) != accounts or len(closing) != accounts:
        return None
    if any(type(value) is not int or value < 0 for value in [*opening, *closing, fee]):
        return None
    return {"opening": str(sum(opening)), "closing": str(sum(closing)), "fee": str(fee), "accounts": accounts}


def parse_receipt(signature, data):
    message = data["transaction"]["message"]
    keys = message["accountKeys"]
    meta = data.get("meta") or {}
    owners = {}
    for item in [*(meta.get("preTokenBalances") or []), *(meta.get("postTokenBalances") or [])]:
        owners[keys[item["accountIndex"]]["pubkey"]] = item
    numbered = [(str(i), row) for i, row in enumerate(message["instructions"])]
    numbered.extend((f'{group["index"]}.{i}', row) for group in meta.get("innerInstructions") or [] for i, row in enumerate(group["instructions"]))
    transfers = []
    succeeded = "err" in meta and meta["err"] is None
    for path, instruction in numbered if succeeded else []:
        parsed = instruction.get("parsed") or {}
        if not isinstance(parsed, dict):
            continue
        program = instruction.get("programId")
        kind = parsed.get("type")
        stake_withdrawal = program == STAKE and kind == "withdraw"
        if not stake_withdrawal and kind not in {"transfer", "transferChecked", "transferWithSeed", "transferCheckedWithFee"}:
            continue
        info = parsed.get("info", {})
        source, destination = info.get("stakeAccount" if stake_withdrawal else "source"), info.get("destination")
        if not valid_key(source, 32) or not valid_key(destination, 32):
            continue
        if stake_withdrawal and type(info.get("lamports")) is int and info["lamports"] > 0:
            row = {"asset": "SOL", "atomic": str(info["lamports"]), "decimals": 9,
                   "authority": info.get("withdrawAuthority"), "operation": "Stake withdrawal"}
        elif program == SYSTEM and info.get("lamports") is not None:
            row = {"asset": "SOL", "atomic": str(info["lamports"]), "decimals": 9, "authority": info.get("sourceBase", source)}
        elif program in SPL_PROGRAMS:
            source_account = owners.get(source, {})
            destination_account = owners.get(destination, {})
            amount = info.get("tokenAmount") or {}
            decimals = amount.get("decimals", source_account.get("uiTokenAmount", {}).get("decimals"))
            row = {"asset": info.get("mint") or source_account.get("mint") or destination_account.get("mint"),
                   "atomic": amount.get("amount", info.get("amount")), "decimals": decimals,
                   "authority": info.get("authority"), "source_owner": source_account.get("owner"),
                   "destination_owner": destination_account.get("owner")}
            if info.get("feeAmount") is not None:
                row["withheld_fee"] = info["feeAmount"]
        else:
            continue
        transfers.append({**row, "path": path, "source": source, "destination": destination, "program": program})
    return {
        "signature": signature, "slot": data["slot"], "time": data.get("blockTime"), "success": succeeded,
        "fee_payer": keys[0]["pubkey"], "signers": [key["pubkey"] for key in keys if key.get("signer")],
        "programs": sorted({row["programId"] for _, row in numbered if row.get("programId")}),
        "balance_totals": native_balance_totals(meta, len(keys)),
        "transfers": transfers, "actions": [action for path, instruction in numbered
            if succeeded and (action := protocol_action(path, instruction))],
        "source": "https://explorer.solana.com/tx/" + signature,
    }


def recent_funding(address, depth=2, before=None):
    if not valid_key(address, 32):
        raise ValueError("Enter a valid Solana account address.")
    if depth not in (1, 2, 3):
        raise ValueError("Choose one to three hops.")
    limit = 6
    maximum_receipts = 24
    cutoff = receipt(before)["slot"] if before else None
    queue = deque([(address, 1, before, cutoff, frozenset((address,)))])
    visited, results, errors = set(), {}, []
    scanned = 0

    def load(signature):
        try:
            return receipt(signature), None
        except (LookupError, RuntimeError, URLError, TimeoutError) as error:
            return None, str(error)

    with ThreadPoolExecutor(max_workers=4) as workers:
        while queue and scanned < maximum_receipts:
            target, hop, cursor, earlier_than, path = queue.popleft()
            key = (target, cursor)
            if key in visited:
                continue
            visited.add(key)
            query = {"limit": min(limit, maximum_receipts - scanned), "commitment": "finalized"}
            if cursor:
                query["before"] = cursor
            try:
                rows = rpc("getSignaturesForAddress", [target, query]) or []
            except (RuntimeError, URLError, TimeoutError) as error:
                errors.append(str(error))
                continue
            signatures = [row["signature"] for row in rows if row.get("err") is None and (earlier_than is None or row["slot"] < earlier_than)]
            scanned += len(rows)
            for record, error in workers.map(load, signatures):
                if error:
                    errors.append(error)
                    continue
                for tx in record["transfers"]:
                    if tx["asset"] != "SOL" or tx["destination"] != target or tx["source"] in path or int(tx["atomic"]) <= 0:
                        continue
                    edge_key = (record["signature"], tx["path"])
                    edge = {**tx, "hop": hop, "signature": record["signature"], "slot": record["slot"], "time": record["time"], "source_url": record["source"]}
                    if edge_key not in results or hop < results[edge_key]["hop"]:
                        results[edge_key] = edge
                    if hop < depth:
                        queue.append((tx["source"], hop + 1, record["signature"], record["slot"], path | {tx["source"]}))
    return {"seed": address, "before": before, "depth": depth, "scanned": scanned,
            "max_receipts": maximum_receipts, "per_address": limit, "errors": list(dict.fromkeys(errors)),
            "edges": sorted(results.values(), key=lambda item: (item["hop"], -item["slot"], item["signature"], item["path"]))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--signature")
    group.add_argument("--address")
    group.add_argument("--sample", action="store_true")
    parser.add_argument("--depth", type=int, choices=(1, 2, 3), default=2)
    parser.add_argument("--before")
    parser.add_argument("--save-trace", action="store_true", help="Save a complete, nonempty address result as the offline funding example")
    args = parser.parse_args()
    if args.save_trace and not args.address:
        parser.error("--save-trace requires --address")
    result = recent_funding(args.address, args.depth, args.before) if args.address else receipt(args.signature or REFERENCE)
    if args.save_trace:
        if not result["edges"] or result["errors"]:
            parser.exit(1, "Saving an example requires observed transfers and successful reads for the scanned entries.\n")
        result["captured_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        output = ROOT / "web" / "funding-example.js"
        pending = output.with_suffix(".tmp")
        pending.write_text("window.CASEBOOK_FUNDING_EXAMPLE = " + json.dumps(result, ensure_ascii=True, allow_nan=False, separators=(",", ":")) + ";\n", encoding="utf-8")
        pending.replace(output)
        print(f"Saved {len(result['edges'])} observed transfers from {result['scanned']} scanned entries.")
    elif args.sample:
        output = ROOT / "web" / "reference-data.js"
        output.write_text("window.CASEBOOK_REFERENCE = " + json.dumps(result, ensure_ascii=True, allow_nan=False, separators=(",", ":")) + ";\n", encoding="utf-8")
        print(f"Captured {len(result['transfers'])} verified transfers at slot {result['slot']}")
    else:
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
