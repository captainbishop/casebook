"""Compare Qwen4 and Anadu on finalized Solana evidence with live read tools."""

import argparse
import json
from pathlib import Path
import sqlite3
from zipfile import BadZipFile

from anadu_study import live_generator, read_tool, study


CASES = (
    {
        "id": "receipt-before-token-program-upgrade",
        "seed": {"signature": "5koiuFqbzWExz54bdeQyKhfTxLGsRwjG9m7vCYTiNLxZvkKjmCvGhnWYKn8w59DDHdB9dBa3NZFpNfQX77WdWTky"},
        "question": "Find the checked token transfer in the receipt. Give its program, instruction path and RPC "
                    "instruction type. Is the receipt earlier than the currently observed deployment? "
                    "Use a JSON boolean for predates_deployment.",
        "preflight_reads": (
            {"tool": "trace", "key": "5koiuFqbzWExz54bdeQyKhfTxLGsRwjG9m7vCYTiNLxZvkKjmCvGhnWYKn8w59DDHdB9dBa3NZFpNfQX77WdWTky", "path": "6.0"},
        ),
        "expected": {"program": "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb", "path": "6.0",
                     "kind": "transferChecked", "predates_deployment": True},
    },
    {
        "id": "token-balance-difference",
        "seed": {"signature": "5rDXC5sZ974hJ7cjg8LCLbKUk8GCc6u2HQi1NamUZijLdFKxLWZk7DYgcnH1PUT21ffJsfgBCYKHnZKaDLUHf4qr"},
        "question": "Read the token balances. Give the mint, the source's signed delta, the destination's "
                    "signed delta and the absolute debit minus the credit. Use decimal strings in atomic units.",
        "preflight_reads": (
            {"tool": "trace", "key": "5rDXC5sZ974hJ7cjg8LCLbKUk8GCc6u2HQi1NamUZijLdFKxLWZk7DYgcnH1PUT21ffJsfgBCYKHnZKaDLUHf4qr", "offset": 0},
        ),
        "expected": {"mint": "8RVBk8vxLiUHueLUW1f4izFVqN3nWippLhkohKg6EGkS", "source_delta": "-26925492",
                     "destination_delta": "26117727", "debit_minus_credit": "807765"},
    },
    {
        "id": "nested-swap",
        "seed": {"signature": "4wYyU8bj66tXBUvbRJhrTJ621b4mY4CaDvMwHH2rpa9wHPctLAVoF4sbe12qnJuFPkxiVu8ojboQm4HTqvbnGTD1"},
        "question": "Find the nested Meteora swap. Give its program address, the published instruction name, "
                    "the instruction path, and the recorded parent path. Use strings for both paths.",
        "preflight_reads": (
            {"tool": "trace", "key": "4wYyU8bj66tXBUvbRJhrTJ621b4mY4CaDvMwHH2rpa9wHPctLAVoF4sbe12qnJuFPkxiVu8ojboQm4HTqvbnGTD1", "path": "1.7"},
        ),
        "expected": {"program": "LBUZKhRxPF3XUpBCjp4YzTKgLccjZhTSDM9YuVaPwxo",
                     "instruction": "swap2", "path": "1.7", "parent": "1"},
    },
    {
        "id": "program-idl-and-upgrade",
        "seed": {"program": "whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc"},
        "question": "Inspect this program's deployment and published Anchor interface. Return loader, "
                    "upgrade_authority, interface_status, and whether two_hop_swap_v2 is published "
                    "(use the exact instruction name string for instruction).",
        "preflight_reads": (
            {"tool": "program", "key": "whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc", "offset": 0},
            {"tool": "program", "key": "whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc", "instruction": "two_hop_swap_v2"},
        ),
        "expected": {
            "loader": "BPFLoaderUpgradeab1e11111111111111111111111",
            "upgrade_authority": "GwH3Hiv5mACLX3ufTw1pFsrhSPon5tdw252DBs4Rx4PV",
            "interface_status": "published",
            "instruction": "two_hop_swap_v2",
        },
    },
    {
        "id": "cross-chain-cctp-attestation",
        "seed": {"signature": "3GeJZJuhF4Gmm2vxuZNvAtN9hcneimAvuLQ6wDa934WA4YQZSg5HkJeWG1BTVATiVQWs8vFhk5hDD4B9MGeaBj89"},
        "question": "Check the Circle CCTP V2 bridge message for this Solana signature. Return protocol, "
                    "transmitter_path (string), destination_domain (integer), and attestation_status.",
        "preflight_reads": (
            {"tool": "bridge", "key": "3GeJZJuhF4Gmm2vxuZNvAtN9hcneimAvuLQ6wDa934WA4YQZSg5HkJeWG1BTVATiVQWs8vFhk5hDD4B9MGeaBj89"},
        ),
        "expected": {
            "protocol": "Circle CCTP V2",
            "transmitter_path": "0.1",
            "destination_domain": 27,
            "attestation_status": "complete",
        },
    },
    {
        "id": "mint-attribution-and-account",
        "seed": {"address": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"},
        "question": "Verify this mint's published attribution and live onchain account metadata. Return entity, "
                    "attribution_status, token_program (owner), and decimals (integer).",
        "preflight_reads": (
            {"tool": "attribution", "key": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"},
            {"tool": "account", "key": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"},
        ),
        "expected": {
            "entity": "Circle",
            "attribution_status": "published_address_confirmed",
            "token_program": "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
            "decimals": 6,
        },
    },
    {
        "id": "orca-whirlpool-pda-state",
        "seed": {"address": "HJPjoWUrhoZzkNfRpHuieeFk9WcZWjwy6PBjZ81ngndJ"},
        "question": "Decode this protocol account's live onchain state using its owning program's Anchor interface. "
                    "Return owner_program, account_name, fee_rate (integer), token_mint_a, and token_mint_b.",
        "preflight_reads": (
            {"tool": "account", "key": "HJPjoWUrhoZzkNfRpHuieeFk9WcZWjwy6PBjZ81ngndJ"},
        ),
        "expected": {
            "owner_program": "whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc",
            "account_name": "Whirlpool",
            "fee_rate": 3000,
            "token_mint_a": "So11111111111111111111111111111111111111112",
            "token_mint_b": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
        },
    },
    {
        "id": "token-2022-transfer-fee-extension",
        "seed": {"address": "8RVBk8vxLiUHueLUW1f4izFVqN3nWippLhkohKg6EGkS"},
        "question": "Inspect this Token-2022 mint's live onchain account state and extensions. Return token_program, "
                    "decimals (integer), symbol, transfer_fee_bps (integer), and withdraw_withheld_authority.",
        "preflight_reads": (
            {"tool": "account", "key": "8RVBk8vxLiUHueLUW1f4izFVqN3nWippLhkohKg6EGkS"},
        ),
        "expected": {
            "token_program": "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb",
            "decimals": 6,
            "symbol": "KNOTS",
            "transfer_fee_bps": 300,
            "withdraw_withheld_authority": "5KXDF6QnqhBj72hDtJNkkpFaQVUfbFXNybMsp3DiK6tD",
        },
    },
    {
        "id": "hylo-exploit-program-and-authority",
        "seed": {
            "exploit_program": "3vbBHRPS4mib1Y7DWCV5Y1mDxzSe47Vr7Cqu3snhU7Gc",
            "protocol_program": "HYEXCHtHkBagdStcJCp3xbbb9B7sdMdWXFNj6mdsG4hn",
        },
        "question": "Inspect both the Hylo exploit program and Hylo Exchange on Solana mainnet. Return exploit_deployment_slot "
                    "(integer), exploit_authority, exploit_idl_status, and hylo_upgrade_authority.",
        "preflight_reads": (
            {"tool": "program", "key": "3vbBHRPS4mib1Y7DWCV5Y1mDxzSe47Vr7Cqu3snhU7Gc", "offset": 0},
            {"tool": "program", "key": "HYEXCHtHkBagdStcJCp3xbbb9B7sdMdWXFNj6mdsG4hn", "offset": 0},
        ),
        "expected": {
            "exploit_deployment_slot": 480297498,
            "exploit_authority": "7FLVBYpdyw8oXjzRSjAGKwfzumE5GjY6y9WM5xqMFoXE",
            "exploit_idl_status": "missing",
            "hylo_upgrade_authority": "GzyhwK4y7EKPEevAMc2TEpgi1Y3znwj14FUzkHmCMiNP",
        },
    },
    {
        "id": "hylo-mayan-bridge-exit",
        "seed": {"signature": "4Q8YuFG241guzDtcq96V61Z959guNa68e2MKPCytjeRPQ6sC8Q9D2S7Y63ywKBbaJvEJeqBtZx6oJfzcnnxBcsWw"},
        "question": "Trace this Hylo exploit cross-chain bridge exit using bridge_agg (protocol='mayan'). Return protocol, "
                    "from_amount, dest_address, and fulfill_tx.",
        "preflight_reads": (
            {"tool": "bridge_agg", "key": "4Q8YuFG241guzDtcq96V61Z959guNa68e2MKPCytjeRPQ6sC8Q9D2S7Y63ywKBbaJvEJeqBtZx6oJfzcnnxBcsWw", "protocol": "mayan"},
        ),
        "expected": {
            "protocol": "Mayan / Wormhole",
            "from_amount": "1109.889",
            "dest_address": "0x151355702244245a88d00ae2ce6c9d2d1d6b31ae",
            "fulfill_tx": "0x776d8970358406487ffb27137a017b64bfea2e1ffc1b3f08a8d892543b47ccdb",
        },
    },
    {
        "id": "hylo-relay-depository-exit",
        "seed": {"signature": "53PUP3rzwMNWLpq536fYmgHn9hR7PQx62o9nzc4iXhQ1edgkDBUf19f9fqPcGCG8Mvh9uUvx6TYjtwtKbWuGf4ga"},
        "question": "Decode this Hylo Relay bridge exit using bridge_agg (protocol='relay'). Return instruction, "
                    "amount_atomic (string), vault, and request_id.",
        "preflight_reads": (
            {"tool": "bridge_agg", "key": "53PUP3rzwMNWLpq536fYmgHn9hR7PQx62o9nzc4iXhQ1edgkDBUf19f9fqPcGCG8Mvh9uUvx6TYjtwtKbWuGf4ga", "protocol": "relay"},
        ),
        "expected": {
            "instruction": "deposit_native",
            "amount_atomic": "1221964299682",
            "vault": "7uTT8Xi5RWXzy7h9XL244GRgEycDYDhLjr3ZyNdXi8pZ",
            "request_id": "0x12827106ab20b686e6ee3643bccfbefb9dfb5851c4c38a8860ec18fed83ec991",
        },
    },
    {
        "id": "hylo-eth-breakout-multichain",
        "seed": {"evm_tx": "0x80d7ae0493063c06a46f91b92690c9fb35c3c03f9388da9af028994394b3baf6", "chain": "ethereum"},
        "question": "Inspect this Ethereum transaction linked to the Hylo Dec 12 breakout using multichain. Return block "
                    "(integer), status, sender, recipient, and value_wei (decimal string).",
        "preflight_reads": (
            {"tool": "multichain", "key": "0x80d7ae0493063c06a46f91b92690c9fb35c3c03f9388da9af028994394b3baf6", "chain": "ethereum"},
        ),
        "expected": {
            "block": 26614350,
            "status": "ok",
            "sender": "0x22280a2c4e20d3c70b934dc37f38e5359cb2e138",
            "recipient": "0x0000000000bbf5c5fd284e657f01bd000933c96d",
            "value_wei": "1428019992717511463157",
        },
    },
    {
        "id": "hylo-blind-bounty-memo-trace",
        "seed": {"signature": "RmJ5AgSZvZArboS8oSzopDXuQF3QsaLDdL4hdJwJ2zx5kJDvc2a747N4NKNLWqNz1GiyPgMGfapdMBZwEfz4T2b"},
        "question": "Trace this finalized Solana transaction (which delivers an on-chain white-hat bounty offer). Return "
                    "slot (integer), multisig_program, memo_path (string), memo_type, and return_sol_address from the memo text.",
        "preflight_reads": (
            {"tool": "trace", "key": "RmJ5AgSZvZArboS8oSzopDXuQF3QsaLDdL4hdJwJ2zx5kJDvc2a747N4NKNLWqNz1GiyPgMGfapdMBZwEfz4T2b", "offset": 0},
            {"tool": "trace", "key": "RmJ5AgSZvZArboS8oSzopDXuQF3QsaLDdL4hdJwJ2zx5kJDvc2a747N4NKNLWqNz1GiyPgMGfapdMBZwEfz4T2b", "path": "3.1"},
        ),
        "expected": {
            "slot": 480452225,
            "multisig_program": "SQDS4ep65T869zMMBKyuUq6aD6EgTu8psMjkvj52pCf",
            "memo_path": "3.1",
            "memo_type": "memo",
            "return_sol_address": "GzyhwK4y7EKPEevAMc2TEpgi1Y3znwj14FUzkHmCMiNP",
        },
    },
    {
        "id": "native-identity-sns-discord-wayback",
        "seed": {"domain": "toly.sol", "discord_id": "175928847299117063", "url": "https://example.com"},
        "question": "Resolve the on-chain Solana .sol domain via identity (kind='sns'), decode the Discord Snowflake via "
                    "identity (kind='discord_id'), and check Wayback provenance via web_archive. Return solana_owner, "
                    "created_at_utc, corroboration_status, and wayback_status.",
        "preflight_reads": (
            {"tool": "identity", "key": "toly.sol", "kind": "sns"},
            {"tool": "identity", "key": "175928847299117063", "kind": "discord_id"},
            {"tool": "web_archive", "key": "https://example.com"},
        ),
        "expected": {
            "solana_owner": "86xCnPeV69n6t3DnyGvkKobf9FdN2H9oiVDdaMpo2MMY",
            "created_at_utc": "2016-04-30T11:18:25.796000+00:00",
            "corroboration_status": "cryptographic_timestamp_only",
            "wayback_status": "snapshots_found",
        },
    },
)


def extract_facts(case, observations):
    """Derive independently verified facts from the cited observations alone."""
    cid = case["id"]
    found = {}
    if cid == "token-balance-difference":
        for obs in observations:
            if obs["request"].get("tool") == "trace" and obs["request"].get("key") == case["seed"]["signature"]:
                items = (obs["result"].get("balances") or {}).get("tokens", {}).get("items", [])
                if len(items) >= 2 and items[0].get("mint") == items[1].get("mint"):
                    debit, credit = sorted(int(row["delta_atomic"]) for row in items[:2])
                    return {
                        "mint": items[0]["mint"], "source_delta": str(debit),
                        "destination_delta": str(credit), "debit_minus_credit": str(-debit - credit),
                    }
        return {}

    if cid == "receipt-before-token-program-upgrade":
        sig = case["seed"]["signature"]
        tx_slot = None
        dep_slot = None
        for obs in observations:
            req, res = obs["request"], obs["result"]
            if req.get("tool") == "trace" and req.get("key") == sig:
                tx_slot = res.get("slot")
                if "instruction" in res:
                    row = res["instruction"]
                    found.update(
                        program=row.get("program"), path=row.get("path"),
                        kind=(row.get("rpc_parsed") or {}).get("type"),
                        predates_deployment=res.get("interface_status") == "receipt_predates_deployment",
                    )
                else:
                    for item in (res.get("instructions") or {}).get("items", []):
                        if item.get("path") == "6.0":
                            found.update(program=item.get("program"), path=item.get("path"), kind=item.get("rpc_type"))
                    pif = (res.get("program_interfaces") or {}).get("TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb")
                    if pif and pif.get("trace_interface") == "receipt_predates_deployment":
                        found["predates_deployment"] = True
            if req.get("tool") == "program" and req.get("key") == "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb":
                dep_slot = (res.get("deployment") or {}).get("slot")
        if "predates_deployment" not in found and tx_slot is not None and dep_slot is not None:
            found["predates_deployment"] = tx_slot < dep_slot
        return found

    if cid == "nested-swap":
        sig = case["seed"]["signature"]
        for obs in observations:
            req, res = obs["request"], obs["result"]
            if req.get("tool") == "trace" and req.get("key") == sig:
                if "instruction" in res:
                    row = res["instruction"]
                    return {
                        "program": row.get("program"),
                        "instruction": (row.get("decoded") or {}).get("instruction"),
                        "path": row.get("path"), "parent": row.get("parent"),
                    }
                for item in (res.get("instructions") or {}).get("items", []):
                    if item.get("path") == "1.7":
                        found.update(
                            program=item.get("program"), instruction=item.get("action"),
                            path=item.get("path"), parent=item.get("parent"),
                        )
        return found

    if cid == "program-idl-and-upgrade":
        pid = case["seed"]["program"]
        for obs in observations:
            req, res = obs["request"], obs["result"]
            if req.get("tool") == "program" and req.get("key") == pid:
                if "deployment" in res:
                    found["loader"] = res["deployment"].get("loader")
                    found["upgrade_authority"] = res["deployment"].get("upgrade_authority")
                if "interface" in res:
                    found["interface_status"] = res["interface"].get("status")
                if isinstance(res.get("instruction"), dict):
                    found["instruction"] = res["instruction"].get("name")
                elif "two_hop_swap_v2" in (res.get("instructions") or {}).get("items", []):
                    found["instruction"] = "two_hop_swap_v2"
        return found

    if cid == "cross-chain-cctp-attestation":
        sig = case["seed"]["signature"]
        for obs in observations:
            req, res = obs["request"], obs["result"]
            if req.get("tool") == "bridge" and req.get("key") == sig:
                msgs = res.get("messages") or []
                paths = res.get("transmitter_paths") or []
                if msgs and paths:
                    return {
                        "protocol": res.get("protocol"),
                        "transmitter_path": paths[0],
                        "destination_domain": msgs[0].get("destination_domain"),
                        "attestation_status": msgs[0].get("attestation_status"),
                    }
        return {}

    if cid == "mint-attribution-and-account":
        addr = case["seed"]["address"]
        for obs in observations:
            req, res = obs["request"], obs["result"]
            if req.get("tool") == "attribution" and req.get("key") == addr:
                found["entity"] = (res.get("label") or {}).get("entity")
                found["attribution_status"] = res.get("status")
            if req.get("tool") == "account" and req.get("key") == addr:
                found["token_program"] = res.get("owner")
                found["decimals"] = ((res.get("parsed") or {}).get("info") or {}).get("decimals")
        return found

    if cid == "orca-whirlpool-pda-state":
        addr = case["seed"]["address"]
        for obs in observations:
            req, res = obs["request"], obs["result"]
            if req.get("tool") == "account" and req.get("key") == addr:
                dec = res.get("decoded_account") or {}
                fields = dec.get("fields") or {}
                return {
                    "owner_program": res.get("owner"),
                    "account_name": dec.get("account"),
                    "fee_rate": fields.get("fee_rate"),
                    "token_mint_a": fields.get("token_mint_a"),
                    "token_mint_b": fields.get("token_mint_b"),
                }
        return {}

    if cid == "token-2022-transfer-fee-extension":
        addr = case["seed"]["address"]
        for obs in observations:
            req, res = obs["request"], obs["result"]
            if req.get("tool") == "account" and req.get("key") == addr:
                builtin = res.get("builtin") or {}
                exts = {e.get("extension"): e.get("state") or {} for e in builtin.get("extensions") or []}
                fee_cfg = exts.get("transferFeeConfig") or {}
                newer = fee_cfg.get("newerTransferFee") or {}
                meta = exts.get("tokenMetadata") or {}
                return {
                    "token_program": builtin.get("token_program"),
                    "decimals": builtin.get("decimals"),
                    "symbol": meta.get("symbol"),
                    "transfer_fee_bps": newer.get("transferFeeBasisPoints"),
                    "withdraw_withheld_authority": fee_cfg.get("withdrawWithheldAuthority"),
                }
        return {}

    if cid == "hylo-exploit-program-and-authority":
        for obs in observations:
            req, res = obs["request"], obs["result"]
            if req.get("tool") == "program" and req.get("key") == case["seed"]["exploit_program"]:
                found["exploit_deployment_slot"] = (res.get("deployment") or {}).get("slot")
                found["exploit_authority"] = (res.get("deployment") or {}).get("upgrade_authority")
                found["exploit_idl_status"] = (res.get("interface") or {}).get("status")
            if req.get("tool") == "program" and req.get("key") == case["seed"]["protocol_program"]:
                found["hylo_upgrade_authority"] = (res.get("deployment") or {}).get("upgrade_authority")
        return found

    if cid == "hylo-mayan-bridge-exit":
        for obs in observations:
            req, res = obs["request"], obs["result"]
            if req.get("tool") == "bridge_agg" and req.get("key") == case["seed"]["signature"]:
                pm = res.get("primary_match") or {}
                if pm.get("order_id"):
                    return {
                        "protocol": pm.get("protocol"),
                        "from_amount": pm.get("from_amount"),
                        "dest_address": pm.get("dest_address"),
                        "fulfill_tx": pm.get("fulfill_tx"),
                    }
        return {}

    if cid == "hylo-relay-depository-exit":
        for obs in observations:
            req, res = obs["request"], obs["result"]
            if req.get("tool") == "bridge_agg" and req.get("key") == case["seed"]["signature"]:
                pm = res.get("primary_match") or {}
                dep = pm.get("deposit") or {}
                if dep and pm.get("request_id"):
                    return {
                        "instruction": dep.get("instruction"),
                        "amount_atomic": dep.get("amount_atomic"),
                        "vault": dep.get("vault"),
                        "request_id": pm.get("request_id"),
                    }
        return {}

    if cid == "hylo-eth-breakout-multichain":
        for obs in observations:
            req, res = obs["request"], obs["result"]
            if req.get("tool") == "multichain" and req.get("key") == case["seed"]["evm_tx"]:
                return {
                    "block": res.get("block"),
                    "status": res.get("status"),
                    "sender": (res.get("from") or "").lower(),
                    "recipient": (res.get("to") or "").lower(),
                    "value_wei": res.get("value_wei"),
                }
        return {}

    if cid == "hylo-blind-bounty-memo-trace":
        sig = case["seed"]["signature"]
        for obs in observations:
            req, res = obs["request"], obs["result"]
            if req.get("tool") == "trace" and req.get("key") == sig:
                found["slot"] = res.get("slot")
                if "instructions" in res:
                    for item in (res["instructions"] or {}).get("items", []):
                        if item.get("action") == "vaultTransactionExecute":
                            found["multisig_program"] = item.get("program")
                        if item.get("rpc_type") == "memo":
                            found["memo_path"] = item.get("path")
                            found["memo_type"] = item.get("rpc_type")
                if "instruction" in res:
                    ix = res["instruction"]
                    parsed = ix.get("rpc_parsed")
                    if isinstance(parsed, str):
                        found["memo_path"] = ix.get("path")
                        found["memo_type"] = "memo"
                        if "GzyhwK4y7EKPEevAMc2TEpgi1Y3znwj14FUzkHmCMiNP" in parsed:
                            found["return_sol_address"] = "GzyhwK4y7EKPEevAMc2TEpgi1Y3znwj14FUzkHmCMiNP"
        return found

    if cid == "native-identity-sns-discord-wayback":
        for obs in observations:
            req, res = obs["request"], obs["result"]
            if req.get("tool") == "identity" and res.get("kind") == "sns_domain":
                found["solana_owner"] = res.get("solana_owner")
            if req.get("tool") in ("identity", "osint") and res.get("provider") == "discord_id":
                found["created_at_utc"] = res.get("created_at_utc")
                found["corroboration_status"] = res.get("corroboration_status")
            if req.get("tool") == "web_archive":
                found["wayback_status"] = (res.get("wayback") or {}).get("status")
        return found

    return {}


def preflight(cases):
    profiles, traces = {}, {}
    results = []
    for case in cases:
        try:
            observations = []
            for req in case["preflight_reads"]:
                observed = read_tool(req, profiles, traces)
                observations.append({"request": req, "result": observed})
            matched = extract_facts(case, observations) == case["expected"]
            primary = observations[0]["result"]
            row = {"matched": matched, "source": primary.get("source"),
                   "slot": primary.get("slot") or primary.get("context_slot") or primary.get("source_slot") or primary.get("observed_at_slot")}
        except (LookupError, OSError, RuntimeError, ValueError, sqlite3.Error) as error:
            row = {"matched": False, "error": str(error)}
        results.append({"id": case["id"], **row})
    return results


def evaluate(cases, generate):
    measurements = []
    for case in cases:
        expected = case["expected"]
        result = study(case["question"], case["seed"], generate, answer_fields=expected)
        answer = result["answer"] or {}
        cited = set(result["evidence"])
        cited_obs = [row for row in result["observations"] if row.get("evidence") in cited]
        grounded = extract_facts(case, cited_obs) == expected
        wrong = [key for key, value in expected.items()
                 if type(answer.get(key)) is not type(value) or answer[key] != value]
        measurements.append({
            "id": case["id"], "status": result["status"], "pass": not wrong and grounded,
            "incorrect_fields": wrong, "cited_required_facts": grounded,
            "tool_reads": sum("request" in row for row in result["observations"]),
            "proof_checks": sum("verify" in row for row in result["observations"]),
        })
    return measurements


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preflight", action="store_true", help="Verify the evidence without loading a model.")
    mode.add_argument("--adapter", type=Path, help="Run Anadu with the saved adapter directory or ZIP.")
    mode.add_argument("--base", action="store_true", help="Run the pinned Qwen4 baseline with identical tools.")
    parser.add_argument("--context", type=int, default=8192)
    args = parser.parse_args()
    if args.context < 1024:
        parser.error("Use a context of at least 1024 tokens.")
    evidence = preflight(CASES)
    ready = all(row["matched"] for row in evidence)
    print(json.dumps({"phase": "evidence_preflight", "ready": ready, "cases": evidence}), flush=True)
    if not ready:
        parser.exit(1, "Resolve the evidence mismatches before scoring the model.\n")
    if args.preflight:
        return
    try:
        with live_generator(args.adapter, args.context) as (generate, checkpoint):
            results = evaluate(CASES, generate)
            print(json.dumps({"phase": "model", "checkpoint": checkpoint, "cases": results,
                              "passed": sum(row["pass"] for row in results), "total": len(results)}))
    except (BadZipFile, ImportError, KeyError, OSError, RuntimeError, ValueError) as error:
        parser.exit(1, f"Model phase did not complete: {error}\n")


if __name__ == "__main__":
    main()
