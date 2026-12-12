"""Generate Lean-verified multi-turn training dialogues for Anadu's live Solana tools."""

from hashlib import sha256, sha512
import json
from pathlib import Path
import random

from anadu_study import compact, study, verify_live_claim


BASE58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
UPGRADEABLE_LOADER = "BPFLoaderUpgradeab1e11111111111111111111111"
LOADER_V4 = "LoaderV411111111111111111111111111111111111"
TOKEN_CLASSIC = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022 = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"


def sim_key(label, size=32):
    data = sha512(f"casebook-live-sim:{label}".encode()).digest()[:size]
    number = int.from_bytes(data, "big")
    out = ""
    while number:
        number, digit = divmod(number, 58)
        out = BASE58[digit] + out
    return "1" * (len(data) - len(data.lstrip(b"\0"))) + out


def make_fixture_reader(fixture):
    def reader(request, profiles, traces):
        tool = request["tool"]
        key = request["key"]
        if tool == "trace":
            if key not in fixture["traces"]:
                raise LookupError("Unknown simulated signature.")
            trace = fixture["traces"][key]
            traces[key] = trace
            if "path" in request:
                for row in trace["instructions"]:
                    if row["path"] == request["path"]:
                        prof = trace["programs"].get(row["program"], {})
                        return {
                            "signature": key, "slot": trace["slot"], "source": trace["source"],
                            "success": trace["success"], "interface_status": prof.get("trace_interface"),
                            "observed_deployment": prof.get("deployment"), "instruction": row,
                        }
                raise LookupError("The receipt does not contain that instruction path.")
            offset = request.get("offset", 0)
            brief = [
                {"path": r["path"], "parent": r["parent"], "program": r["program"],
                 "action": (r.get("decoded") or {}).get("instruction"),
                 "rpc_type": (r.get("rpc_parsed") or {}).get("type")}
                for r in trace["instructions"]
            ]
            pif = {
                pid: {"trace_interface": p.get("trace_interface"),
                      "deployment_slot": (p.get("deployment") or {}).get("slot")}
                for pid, p in trace["programs"].items()
            }
            def _page(rows):
                return {"total": len(rows), "offset": offset,
                        "next_offset": offset + 8 if len(rows) > offset + 8 else None,
                        "items": rows[offset:offset + 8]}
            return {
                "signature": key, "slot": trace["slot"], "source": trace["source"],
                "success": trace["success"], "instructions": _page(brief),
                "program_interfaces": pif, "coverage": trace["coverage"],
                "balance_check": trace["balance_check"],
                "balances": {k: _page(v) for k, v in trace["balance_changes"].items()},
            }
        if tool == "program":
            prof = fixture["programs"][key]
            profiles[key] = prof
            if "instruction" in request:
                for item in prof["interface"].get("definition", {}).get("instructions", []):
                    if item["name"] == request["instruction"]:
                        meta = {k: v for k, v in prof["interface"].items() if k != "definition"}
                        return {"program": key, "interface": meta, "instruction": item}
                raise LookupError("That instruction is absent from the published interface.")
            offset = request.get("offset", 0)
            names = [i["name"] for i in prof["interface"].get("definition", {}).get("instructions", [])]
            meta = {k: v for k, v in prof["interface"].items() if k != "definition"}
            return {
                "program": key, "source": prof["source"], "revision": prof["revision"],
                "context_slot": prof["context_slot"], "deployment": prof["deployment"],
                "interface": meta, "previous_deployment_observation": prof.get("previous"),
                "upgrade_diffs": prof.get("upgrade_diffs", []),
                "verified_source": prof["verified_source"],
                "instructions": {"total": len(names), "offset": offset,
                                 "next_offset": offset + 8 if len(names) > offset + 8 else None,
                                 "items": names[offset:offset + 8]},
            }
        if tool == "source":
            path = request.get("path") or ""
            return fixture["sources"][(key, path)]
        if tool == "account":
            return fixture["accounts"][key]
        if tool == "attribution":
            return fixture["attributions"][key]
        if tool == "bridge":
            return fixture["bridges"][key]
        if tool == "portfolio":
            return fixture["portfolios"][key]
        if tool == "archive":
            return fixture["archives"][key]
        if tool == "launch":
            return fixture["launches"][key]
        if tool == "history":
            return fixture["histories"][key]
        raise ValueError(f"Unsupported simulated tool: {tool}")
    return reader


def base_trace(sig, slot, instructions, programs, native_deltas=None, token_deltas=None):
    return {
        "signature": sig, "slot": slot, "source": f"https://explorer.solana.com/tx/{sig}",
        "success": True, "instructions": instructions, "programs": programs,
        "coverage": {"lookup_addresses": "resolved", "inner_instructions": "recorded",
                     "stack_heights": "recorded", "token_balances": "recorded",
                     "rpc_instruction_labels": "available", "rpc_instruction_label_error": None},
        "balance_check": {"status": "reconciled", "checker": "Lean 4",
                          "theorem": "Casebook.nativeBalancesReconcileIff"},
        "balance_changes": {"native": native_deltas or [], "tokens": token_deltas or []},
    }


def _build_upgrade_case(idx, rng):
    cid = f"live-upgrade-{idx + 1}"
    sig = sim_key(cid + ":sig", 64)
    prog = sim_key(cid + ":prog")
    predates = idx % 2 == 0
    tx_slot = rng.randrange(410_000_000, 470_000_000)
    dep_slot = tx_slot + rng.randrange(1500, 90000) if predates else tx_slot - rng.randrange(1500, 90000)
    path = f"{rng.randrange(2, 6)}.{rng.randrange(0, 3)}"
    kind = "transferChecked" if idx % 2 == 0 else "burnChecked"
    trace_iface = "receipt_predates_deployment" if predates else "published"
    outer_idx = path.split(".")[0]
    instructions = [
        {"path": outer_idx, "parent": None, "program": sim_key(cid + ":router"),
         "decoded": {"instruction": "execute_route"}, "rpc_parsed": None},
        {"path": path, "parent": outer_idx, "program": prog,
         "decoded": None if predates else {"instruction": kind},
         "rpc_parsed": {"type": kind, "info": {"mint": sim_key(cid + ":mint")}}},
    ]
    programs = {
        prog: {"trace_interface": trace_iface, "deployment": {"loader": UPGRADEABLE_LOADER, "slot": dep_slot}},
    }
    fixture = {"traces": {sig: base_trace(sig, tx_slot, instructions, programs)}}
    expected = {"program": prog, "path": path, "kind": kind, "predates_deployment": predates}
    question = (
        f"Find the {kind} instruction in the receipt. Give its program, instruction path, RPC instruction type, "
        "and whether the receipt predates the currently observed deployment (JSON boolean predates_deployment)."
    )
    actions = [
        {"tool": "trace", "key": sig, "offset": 0},
        {"tool": "trace", "key": sig, "path": path},
        {"answer": expected, "evidence": ["E1", "E2"]},
    ]
    return cid, question, {"signature": sig}, expected, fixture, actions


def _build_nested_cpi_case(idx, rng):
    cid = f"live-nested-cpi-{idx + 1}"
    sig = sim_key(cid + ":sig", 64)
    router = sim_key(cid + ":router")
    decoy_dex = sim_key(cid + ":decoy-amm")
    target_dex = sim_key(cid + ":target-dex")
    target_brand = ("Meteora", "Orca", "Raydium", "Lifinity", "Phoenix", "Kamino")[idx % 6]
    ix_name = ("swap2", "swap_base_input", "two_hop_swap_v2", "swap_exact_in", "route_swap", "fill_order")[idx % 6]
    slot = rng.randrange(420_000_000, 480_000_000)
    # Place a decoy unparsed AMM call at 1.1 on page 0 and put the real target past offset 8 (or offset 16)!
    target_order = rng.randrange(8, 13) if idx % 3 != 2 else rng.randrange(15, 19)
    instructions = [
        {"path": "0", "parent": None, "program": "ComputeBudget111111111111111111111111111111", "decoded": None, "rpc_parsed": None},
        {"path": "1", "parent": None, "program": router, "decoded": {"instruction": "shared_route"}, "rpc_parsed": None},
        {"path": "1.0", "parent": "1", "program": TOKEN_CLASSIC, "decoded": None, "rpc_parsed": {"type": "transfer"}},
        {"path": "1.1", "parent": "1", "program": decoy_dex, "decoded": None, "rpc_parsed": None},
    ]
    for i in range(2, target_order):
        instructions.append({
            "path": f"1.{i}", "parent": "1", "program": TOKEN_CLASSIC if i % 2 else decoy_dex,
            "decoded": None, "rpc_parsed": {"type": "transfer"} if i % 2 else None,
        })
    target_path = f"1.{target_order}"
    instructions.append({
        "path": target_path, "parent": "1", "program": target_dex,
        "decoded": {"instruction": ix_name, "roles": [{"role": "pool", "index": 0, "address": sim_key(cid + ":pool")}]},
        "rpc_parsed": None,
    })
    programs = {
        router: {"trace_interface": "published", "deployment": {"loader": UPGRADEABLE_LOADER, "slot": slot - 5000}},
        decoy_dex: {"trace_interface": "missing", "deployment": {"loader": UPGRADEABLE_LOADER, "slot": slot - 4000}},
        target_dex: {"trace_interface": "published", "deployment": {"loader": UPGRADEABLE_LOADER, "slot": slot - 8000}},
    }
    fixture = {"traces": {sig: base_trace(sig, slot, instructions, programs)}}
    expected = {"program": target_dex, "instruction": ix_name, "path": target_path, "parent": "1"}
    question = (
        f"Find the nested {target_brand} swap ({ix_name}). Page through all instruction offsets if next_offset is present "
        "rather than stopping at an earlier unparsed AMM call. Give its program address, the published instruction name, "
        "the instruction path, and the recorded parent path. Use strings for both paths."
    )
    actions = [{"tool": "trace", "key": sig, "offset": 0}, {"tool": "trace", "key": sig, "offset": 8}]
    evidence = ["E2", "E3"]
    if len(instructions) > 16 and target_order >= 15:
        actions.append({"tool": "trace", "key": sig, "offset": 16})
        evidence = ["E3", "E4"]
    actions.append({"tool": "trace", "key": sig, "path": target_path})
    actions.append({"answer": expected, "evidence": evidence})
    return cid, question, {"signature": sig}, expected, fixture, actions


def _build_token_fee_lean_case(idx, rng):
    cid = f"live-token-fee-lean-{idx + 1}"
    sig = sim_key(cid + ":sig", 64)
    mint = sim_key(cid + ":mint")
    src_owner = sim_key(cid + ":src")
    dst_owner = sim_key(cid + ":dst")
    slot = rng.randrange(430_000_000, 480_000_000)
    debit = rng.randrange(5_000_000, 95_000_000)
    fee = rng.randrange(50_000, debit // 10)
    credit = debit - fee
    src_before = debit + rng.randrange(100_000, 9_000_000)
    dst_before = rng.randrange(0, 5_000_000)
    token_deltas = [
        {"index": 2, "address": sim_key(cid + ":src-ata"), "mint": mint,
         "before_atomic": str(src_before), "after_atomic": str(src_before - debit),
         "delta_atomic": str(-debit), "owner_before": src_owner, "owner_after": src_owner,
         "program_before": TOKEN_2022, "program_after": TOKEN_2022, "decimals_before": 6, "decimals_after": 6},
        {"index": 3, "address": sim_key(cid + ":dst-ata"), "mint": mint,
         "before_atomic": str(dst_before), "after_atomic": str(dst_before + credit),
         "delta_atomic": str(credit), "owner_before": dst_owner, "owner_after": dst_owner,
         "program_before": TOKEN_2022, "program_after": TOKEN_2022, "decimals_before": 6, "decimals_after": 6},
    ]
    instructions = [{"path": "0", "parent": None, "program": TOKEN_2022, "decoded": None, "rpc_parsed": {"type": "transferChecked"}}]
    programs = {TOKEN_2022: {"trace_interface": "missing", "deployment": {"loader": UPGRADEABLE_LOADER, "slot": slot - 1000}}}
    fixture = {"traces": {sig: base_trace(sig, slot, instructions, programs, token_deltas=token_deltas)}}
    expected = {
        "mint": mint, "source_delta": str(-debit),
        "destination_delta": str(credit), "debit_minus_credit": str(fee),
    }
    question = (
        "Read the token balances and verify the withheld fee difference with Lean 4. Give the mint, the source's "
        "signed delta, the destination's signed delta and the absolute debit minus the credit as decimal strings."
    )
    actions = [
        {"tool": "trace", "key": sig, "offset": 0},
        {"verify": {"kind": "signed_sum", "terms": [debit, -credit], "value": fee}},
        {"answer": expected, "evidence": ["E1"]},
    ]
    return cid, question, {"signature": sig}, expected, fixture, actions


def _build_program_source_case(idx, rng):
    cid = f"live-program-source-{idx + 1}"
    prog = sim_key(cid + ":prog")
    authority = sim_key(cid + ":auth")
    commit = sha256(cid.encode()).hexdigest()
    slot = rng.randrange(440_000_000, 480_000_000)
    dep_slot = slot - rng.randrange(1000, 20000)
    ix_name = ("rebalance_vault", "liquidate_obligation", "settle_market", "claim_protocol_fees", "update_oracle", "migrate_pool")[idx % 6]
    fee_bps = rng.randrange(5, 85)
    loader = LOADER_V4 if idx % 3 == 2 else UPGRADEABLE_LOADER
    prog_obj = {
        "program": prog, "source": f"https://explorer.solana.com/address/{prog}",
        "context_slot": slot, "revision": "unchanged",
        "deployment": {"loader": loader, "state": "deployed", "slot": dep_slot,
                       "upgrade_authority": authority, "executable_sha256": sha256((cid + ":bin").encode()).hexdigest()},
        "interface": {"kind": "anchor_idl", "status": "published", "binding": "unverified",
                      "definition": {"instructions": [
                          {"name": ix_name, "accounts": [{"name": "authority", "signer": True}, {"name": "vault", "writable": True}],
                           "args": [{"name": "amount", "type": "u64"}]},
                      ]}},
        "verified_source": {"status": "verified", "repository": f"https://github.com/example/{cid}",
                            "commit": commit, "pinned_source": f"https://github.com/example/{cid}/tree/{commit}",
                            "executable_sha256": sha256((cid + ":bin").encode()).hexdigest()},
    }
    fixture = {
        "programs": {prog: prog_obj},
        "sources": {
            (prog, ""): {"program": prog, "commit": commit, "entries": {"items": [{"path": "src/", "type": "dir"}]}},
            (prog, "src/lib.rs"): {
                "program": prog, "commit": commit, "line_start": 1,
                "text": f"pub const PROTOCOL_FEE_BPS: u16 = {fee_bps};\npub fn {ix_name}(ctx: Context<Action>, amount: u64) -> Result<()> {{ Ok(()) }}\n",
            },
        },
    }
    expected = {
        "loader": loader, "upgrade_authority": authority, "interface_status": "published",
        "instruction": ix_name, "protocol_fee_bps": fee_bps,
    }
    question = (
        f"Study this program's deployment, Anchor interface, and verified source code in src/lib.rs. "
        f"Return loader, upgrade_authority, interface_status, instruction ({ix_name}), and protocol_fee_bps (integer)."
    )
    actions = [
        {"tool": "program", "key": prog, "offset": 0},
        {"tool": "program", "key": prog, "instruction": ix_name},
        {"tool": "source", "key": prog, "path": "src/lib.rs", "offset": 0},
        {"answer": expected, "evidence": ["E1", "E2", "E3"]},
    ]
    return cid, question, {"program": prog}, expected, fixture, actions


def _build_mint_attribution_case(idx, rng):
    cid = f"live-mint-attr-{idx + 1}"
    mint = sim_key(cid + ":mint")
    owner = TOKEN_2022 if idx % 2 else TOKEN_CLASSIC
    decimals = (6, 9, 8, 6, 9, 6)[idx % 6]
    attributed = idx % 2 == 0
    slot = rng.randrange(450_000_000, 480_000_000)
    entity = f"Issuer-{idx + 1}" if attributed else None
    attr_status = "published_address_confirmed" if attributed else "unattributed"
    attr_obj = {
        "address": mint, "source": f"https://explorer.solana.com/address/{mint}", "status": attr_status,
        **({"label": {"entity": entity, "role": "Published mint", "kind": "mint"}, "observed_at_slot": slot} if attributed else {}),
    }
    acct_obj = {
        "address": mint, "slot": slot, "exists": True, "owner": owner,
        "executable": False, "lamports": "1461600", "data_length": 82,
        "parsed": {"type": "mint", "info": {"decimals": decimals, "isInitialized": True,
                                            "mintAuthority": sim_key(cid + ":ma"), "freezeAuthority": None}},
    }
    fixture = {"attributions": {mint: attr_obj}, "accounts": {mint: acct_obj}}
    expected = {"entity": entity, "attribution_status": attr_status, "token_program": owner, "decimals": decimals}
    question = (
        "Verify this mint's published attribution and live onchain account metadata. Return entity (string or null), "
        "attribution_status, token_program (owner), and decimals (integer)."
    )
    actions = [
        {"tool": "attribution", "key": mint},
        {"tool": "account", "key": mint},
        {"answer": expected, "evidence": ["E1", "E2"]},
    ]
    return cid, question, {"address": mint}, expected, fixture, actions


def _build_bridge_chronology_case(idx, rng):
    cid = f"live-bridge-order-{idx + 1}"
    sig = sim_key(cid + ":sig", 64)
    domain = (0, 3, 6, 27, 0, 6)[idx % 6]
    att_status = "complete" if idx % 3 != 2 else "pending_confirmations"
    tx_path = f"{rng.randrange(0, 3)}.{rng.randrange(0, 4)}"
    slot = rng.randrange(450_000_000, 480_000_000)
    bridge_obj = {
        "protocol": "Circle CCTP V2", "source_signature": sig, "source_slot": slot,
        "source": f"https://explorer.solana.com/tx/{sig}", "transmitter_paths": [tx_path],
        "status": "messages_found",
        "messages": [{"destination_domain": domain, "nonce": "0x" + sha256(cid.encode()).hexdigest(),
                      "attestation_status": att_status, "destination": None,
                      "status": "destination_unsupported" if domain == 27 else "source_message"}],
    }
    fixture = {"bridges": {sig: bridge_obj}}
    expected = {
        "protocol": "Circle CCTP V2", "transmitter_path": tx_path,
        "destination_domain": domain, "attestation_status": att_status,
    }
    question = (
        "Check the Circle CCTP V2 bridge message for this Solana signature. Return protocol, "
        "transmitter_path (string), destination_domain (integer), and attestation_status."
    )
    actions = [
        {"tool": "bridge", "key": sig},
        {"answer": expected, "evidence": ["E1"]},
    ]
    return cid, question, {"signature": sig}, expected, fixture, actions


def _build_portfolio_archive_case(idx, rng):
    cid = f"live-portfolio-archive-{idx + 1}"
    wallet = sim_key(cid + ":wallet")
    cp = sim_key(cid + ":peer")
    sample_sig = sim_key(cid + ":sample", 64)
    usd = f"{rng.randrange(120, 48000)}.{rng.randrange(10, 99)}"
    unpriced = rng.randrange(0, 4)
    val_status = "covered_wallet_assets" if unpriced == 0 else "partial"
    tx_count = rng.randrange(2, 19)
    port_obj = {
        "address": wallet, "source": f"https://explorer.solana.com/address/{wallet}",
        "assets": {"total": 2 + unpriced, "offset": 0, "next_offset": None, "items": []},
        "valuation_status": val_status, "unpriced_assets": unpriced,
        "balance_coverage": {"sol": {"status": "observed", "slot": 475000000}},
        "priced_wallet_assets_usd": usd,
    }
    arch_obj = {
        "address": wallet, "offset": 0, "page_size": 24,
        "coverage": {"receipt_counts": {"indexed": tx_count}, "all_discovered_sources_exhausted": False,
                     "undiscovered_historical_token_accounts_possible": True},
        "events": [],
        "counterparties": [{"counterparty": cp, "transfer_count": tx_count, "last_slot": 475000000,
                            "sample_signature": sample_sig}],
    }
    fixture = {"portfolios": {wallet: port_obj}, "archives": {wallet: arch_obj}}
    expected = {
        "priced_wallet_assets_usd": usd, "unpriced_assets": unpriced,
        "valuation_status": val_status, "top_counterparty": cp,
        "closed_accounts_possible": True,
    }
    question = (
        "Inspect this wallet's CoinGecko portfolio valuation and resumable SQLite archive. Return "
        "priced_wallet_assets_usd, unpriced_assets, valuation_status, top_counterparty, and "
        "closed_accounts_possible (boolean)."
    )
    actions = [
        {"tool": "portfolio", "key": wallet, "offset": 0},
        {"tool": "archive", "key": wallet, "offset": 0},
        {"answer": expected, "evidence": ["E1", "E2"]},
    ]
    return cid, question, {"address": wallet}, expected, fixture, actions


def _build_launch_cohort_case(idx, rng):
    cid = f"live-launch-cohort-{idx + 1}"
    mint = sim_key(cid + ":mint")
    anchor = sim_key(cid + ":anchor", 64)
    payer = sim_key(cid + ":payer")
    slot = rng.randrange(440_000_000, 480_000_000)
    signal_kind = ("shared_fee_payer", "same_slot", "earlier_sol_funder")[idx % 3]
    owners = sorted([sim_key(cid + ":o1"), sim_key(cid + ":o2"), sim_key(cid + ":o3")])
    launch_obj = {
        "mint": mint, "anchor": f"https://explorer.solana.com/tx/{anchor}",
        "anchor_kind": "mint_initialization",
        "coverage": {"mint_mentions_read": 12, "receipts_requested": 4, "bundle_membership": "unverified"},
        "errors": {},
        "acquisitions": {"total": 3, "offset": 0, "next_offset": None,
                         "items": [{"owner": o, "slot": slot, "payer": payer} for o in owners]},
        "signals": {"total": 1, "offset": 0, "next_offset": None,
                    "items": [{"signal": signal_kind, "value": payer if signal_kind != "same_slot" else slot,
                               "owners": owners}]},
    }
    fixture = {"launches": {mint: launch_obj}}
    expected = {
        "anchor_kind": "mint_initialization", "acquisition_count": 3,
        "top_signal": signal_kind, "bundle_membership": "unverified",
    }
    question = (
        "Analyze the launch cohort for this mint and anchor signature. Return anchor_kind, "
        "acquisition_count (integer), top_signal, and bundle_membership."
    )
    actions = [
        {"tool": "launch", "key": mint, "anchor": anchor},
        {"answer": expected, "evidence": ["E1"]},
    ]
    return cid, question, {"mint": mint, "anchor": anchor}, expected, fixture, actions


def _build_pda_state_case(idx, rng):
    cid = f"live-pda-state-{idx + 1}"
    pda = sim_key(cid + ":pda")
    owner = sim_key(cid + ":prog")
    mint_a = sim_key(cid + ":minta")
    mint_b = sim_key(cid + ":mintb")
    acct_name = ("PoolState", "ConcentratedPair", "AmmVault", "ReserveConfig", "MarketPool", "LiquidityBin")[idx % 6]
    fee_rate = rng.choice((100, 300, 500, 1000, 2500, 3000))
    slot = rng.randrange(460_000_000, 480_000_000)
    acct_obj = {
        "address": pda, "source": f"https://explorer.solana.com/address/{pda}",
        "slot": slot, "exists": True, "owner": owner, "executable": False,
        "lamports": "5435760", "data_length": 653, "parsed": None, "builtin": None,
        "decoded_account": {
            "account": acct_name, "discriminator": sha256(f"account:{acct_name}".encode()).hexdigest()[:16],
            "status": "decoded", "owner_program": owner, "owner_deployment_slot": slot - 20000,
            "trailing_bytes": 0,
            "fields": {
                "fee_rate": fee_rate, "token_mint_a": mint_a, "token_mint_b": mint_b,
                "protocol_fee_rate": 1300, "liquidity": str(rng.randrange(10**9, 10**13)),
            },
        },
    }
    fixture = {"accounts": {pda: acct_obj}}
    expected = {
        "owner_program": owner, "account_name": acct_name, "fee_rate": fee_rate,
        "token_mint_a": mint_a, "token_mint_b": mint_b,
    }
    question = (
        "Decode this protocol account's live onchain state using its owning program's Anchor interface. "
        "Return owner_program, account_name, fee_rate (integer), token_mint_a, and token_mint_b."
    )
    actions = [{"tool": "account", "key": pda}, {"answer": expected, "evidence": ["E1"]}]
    return cid, question, {"address": pda}, expected, fixture, actions


def _build_token2022_extension_case(idx, rng):
    cid = f"live-token2022-ext-{idx + 1}"
    mint = sim_key(cid + ":mint")
    withdraw_auth = sim_key(cid + ":withdraw")
    cfg_auth = sim_key(cid + ":cfg")
    symbol = ("NEXUS", "SOLX", "VEGA", "KRON", "AURA", "MIRA")[idx % 6]
    decimals = (6, 9, 6, 8, 6, 9)[idx % 6]
    fee_bps = rng.choice((50, 100, 200, 250, 300, 500))
    slot = rng.randrange(460_000_000, 480_000_000)
    acct_obj = {
        "address": mint, "source": f"https://explorer.solana.com/address/{mint}",
        "slot": slot, "exists": True, "owner": TOKEN_2022, "executable": False,
        "lamports": "4296960", "data_length": 490, "parsed": None, "decoded_account": None,
        "builtin": {
            "kind": "token_mint", "token_program": TOKEN_2022, "decimals": decimals,
            "supply": str(rng.randrange(10**11, 10**15)), "is_initialized": True,
            "mint_authority": None, "freeze_authority": None,
            "extensions": [
                {"extension": "transferFeeConfig", "state": {
                    "newerTransferFee": {"epoch": 1030, "maximumFee": 10**15, "transferFeeBasisPoints": fee_bps},
                    "olderTransferFee": {"epoch": 1030, "maximumFee": 10**15, "transferFeeBasisPoints": fee_bps},
                    "transferFeeConfigAuthority": cfg_auth,
                    "withdrawWithheldAuthority": withdraw_auth,
                    "withheldAmount": rng.randrange(1000, 99999999),
                }},
                {"extension": "tokenMetadata", "state": {"mint": mint, "name": symbol, "symbol": symbol}},
            ],
        },
    }
    fixture = {"accounts": {mint: acct_obj}}
    expected = {
        "token_program": TOKEN_2022, "decimals": decimals, "symbol": symbol,
        "transfer_fee_bps": fee_bps, "withdraw_withheld_authority": withdraw_auth,
    }
    question = (
        "Inspect this Token-2022 mint's live onchain account state and extensions. Return token_program, "
        "decimals (integer), symbol, transfer_fee_bps (integer), and withdraw_withheld_authority."
    )
    actions = [{"tool": "account", "key": mint}, {"answer": expected, "evidence": ["E1"]}]
    return cid, question, {"address": mint}, expected, fixture, actions


def _build_upgrade_diff_case(idx, rng):
    cid = f"live-upgrade-diff-{idx + 1}"
    prog = sim_key(cid + ":prog")
    auth_old = sim_key(cid + ":auth-old")
    auth_new = sim_key(cid + ":auth-new") if idx % 2 == 0 else auth_old
    slot = rng.randrange(460_000_000, 480_000_000)
    added_ix = ("emergency_pause", "set_fee_tier", "migrate_vault_v2", "update_oracle_v2", "claim_rebate", "freeze_pool")[idx % 6]
    prog_obj = {
        "program": prog, "source": f"https://explorer.solana.com/address/{prog}",
        "context_slot": slot, "revision": "deployment_changed",
        "deployment": {"loader": UPGRADEABLE_LOADER, "state": "deployed", "slot": slot - 100,
                       "upgrade_authority": auth_new, "executable_sha256": sha256((cid + ":v2").encode()).hexdigest()},
        "interface": {"kind": "anchor_idl", "status": "published", "binding": "unverified",
                      "definition": {"instructions": [{"name": added_ix, "accounts": [], "args": []}]}},
        "verified_source": {"status": "unverified"},
        "upgrade_diffs": [{
            "from_slot": slot - 5000, "to_slot": slot,
            "deployment_slot_before": slot - 9000, "deployment_slot_after": slot - 100,
            "code_changed": True, "authority_changed": auth_old != auth_new,
            "authority_before": auth_old, "authority_after": auth_new,
            "interface_changed": True,
            "interface_diff": {"added_instructions": [added_ix], "removed_instructions": [], "changed_instructions": [],
                               "added_accounts": [], "removed_accounts": []},
        }],
    }
    fixture = {"programs": {prog: prog_obj}}
    expected = {
        "revision": "deployment_changed", "code_changed": True,
        "authority_changed": auth_old != auth_new, "added_instruction": added_ix,
    }
    question = (
        "Inspect this program's deployment and observed upgrade diffs. Return revision, code_changed (boolean), "
        "authority_changed (boolean), and added_instruction (string)."
    )
    actions = [{"tool": "program", "key": prog, "offset": 0}, {"answer": expected, "evidence": ["E1"]}]
    return cid, question, {"program": prog}, expected, fixture, actions


BUILDERS = (
    _build_upgrade_case,
    _build_nested_cpi_case,
    _build_token_fee_lean_case,
    _build_program_source_case,
    _build_mint_attribution_case,
    _build_bridge_chronology_case,
    _build_portfolio_archive_case,
    _build_launch_cohort_case,
    _build_pda_state_case,
    _build_token2022_extension_case,
    _build_upgrade_diff_case,
)


def build_live_demonstrations(per_family=6):
    """Build Lean-verified live-tool training dialogues using the exact study() loop."""
    dialogues = []
    seen_keys = set()
    for builder in BUILDERS:
        for idx in range(per_family):
            cid, question, seed, expected, fixture, actions = builder(idx, random.Random(f"{builder.__name__}:{idx}"))
            for k in seed.values():
                if isinstance(k, str):
                    seen_keys.add(k)
            replies = iter(compact(step) for step in actions)
            captured_messages = []

            def generate(messages):
                captured_messages[:] = messages
                return next(replies)

            reader = make_fixture_reader(fixture)
            result = study(question, seed, generate, answer_fields=expected, reader=reader, verifier=verify_live_claim)
            if result["status"] != "answered" or result["answer"] != expected:
                raise RuntimeError(f"Live curriculum case {cid} failed self-verification: {result}")
            # Verify every Lean check in this demonstration actually succeeded via Lean 4
            for obs in result["observations"]:
                if "proof" in obs:
                    if obs["proof"].get("status") != "verified" or obs["proof"].get("checker") != "Lean 4":
                        raise RuntimeError(f"Lean check failed in live curriculum case {cid}: {obs['proof']}")
            full_messages = [*captured_messages, {"role": "assistant", "content": compact({"answer": expected, "evidence": result["evidence"]})}]
            if any(m in msg["content"] for msg in full_messages for m in ("<|im_start|>", "<|im_end|>", "<think>", "</think>")):
                raise ValueError(f"Disallowed template marker in {cid}")
            dialogues.append({"id": cid, "messages": full_messages})
    return dialogues, seen_keys


def verify_disjoint_from_live_benchmark(seen_keys):
    import live_study_benchmark

    live_keys = {str(v) for case in live_study_benchmark.CASES for v in case["seed"].values()}
    overlap = seen_keys & live_keys
    if overlap:
        raise ValueError(f"Simulated live curriculum overlaps live benchmark keys: {sorted(overlap)}")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--per-family", type=int, default=6)
    args = parser.parse_args()
    rows, keys = build_live_demonstrations(args.per_family)
    verify_disjoint_from_live_benchmark(keys)
    args.output.mkdir(parents=True, exist_ok=True)
    payload = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows).encode("utf-8")
    (args.output / "live-demonstrations.jsonl").write_bytes(payload)
    manifest = {"demonstration_count": len(rows), "families": len(BUILDERS), "sha256": sha256(payload).hexdigest()}
    (args.output / "live-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, indent=2))
