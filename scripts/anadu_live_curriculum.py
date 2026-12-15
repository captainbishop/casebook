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
MAYAN_SWIFT = "mayan34VedncxdK2XobtvWFDXQASUTBXhUVzt2kKgny"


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
                 "action": (r.get("decoded") or {}).get("instruction") if isinstance(r.get("decoded"), dict) else None,
                 "rpc_type": r["rpc_parsed"].get("type") if isinstance(r.get("rpc_parsed"), dict)
                 else ("memo" if isinstance(r.get("rpc_parsed"), str) else None)}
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
        if tool == "bridge_agg":
            return fixture["bridge_aggs"][key]
        if tool == "multichain":
            res = fixture["multichains"][key]
            if isinstance(res, dict) and res.get("kind") == "tx":
                traces[key] = traces[key.lower()] = res
            return res
        if tool == "pnl":
            return fixture["pnls"][key]
        if tool == "graph":
            return fixture["graphs"][key]
        if tool == "impersonator":
            return fixture["impersonators"][key]
        if tool == "web_archive":
            return fixture["web_archives"][key]
        if tool == "sql":
            return fixture["sqls"][key]
        if tool == "osint":
            return fixture["osints"][(request.get("provider", "discord_id"), key)]
        if tool == "identity":
            return fixture["identities"][key]
        if tool == "net_intel":
            return fixture["net_intels"][key]
        if tool == "auto_trace":
            return fixture["auto_traces"][key]
        if tool == "feed":
            return fixture["feeds"][key]
        if tool == "trench_scan":
            return fixture["trench_scans"][key]
        if tool == "cluster":
            return fixture["clusters"][key]
        if tool == "scorecard":
            return fixture["scorecards"][key]
        if tool == "social_post":
            return fixture["social_posts"][key]
        if tool == "protocol_discovery":
            return fixture["protocol_discoveries"][key]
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


def _sim_evm(label, bytes_len=20):
    return "0x" + sha512(f"casebook-evm:{label}".encode()).digest()[:bytes_len].hex()


def _build_multichain_poisoning_case(idx, rng):
    cid = f"live-multichain-{idx + 1}"
    if idx % 2 == 0:
        tx_hash = _sim_evm(cid + ":tx", 32)
        sender = _sim_evm(cid + ":from", 20)
        recipient = _sim_evm(cid + ":to", 20)
        block = rng.randrange(24_000_000, 27_500_000)
        wei = str(rng.randrange(50, 2500) * 10**18 + rng.randrange(1, 10**15))
        fixture = {"multichains": {tx_hash: {
            "chain": "ethereum", "chain_id": 1, "kind": "tx", "hash": tx_hash,
            "block": block, "status": "ok", "from": sender, "to": recipient,
            "value_wei": wei, "value_native": round(int(wei) / 1e18, 6), "gas_used": 64210,
        }}}
        expected = {"block": block, "status": "ok", "sender": sender, "recipient": recipient, "value_wei": wei}
        question = (
            "Inspect this Ethereum transaction using multichain. Return block (integer), status, "
            "sender, recipient, and value_wei (decimal string)."
        )
        actions = [{"tool": "multichain", "key": tx_hash, "chain": "ethereum"}, {"answer": expected, "evidence": ["E1"]}]
        return cid, question, {"evm_tx": tx_hash, "chain": "ethereum"}, expected, fixture, actions

    addr = _sim_evm(cid + ":collector", 20)
    real_peer = _sim_evm(cid + ":principal", 20)
    spoof = real_peer[:6] + sha256((cid + ":spoof").encode()).hexdigest()[:30] + real_peer[-4:]
    bal = round(rng.uniform(120.0, 4800.0), 4)
    fixture = {"multichains": {addr: {
        "chain": "ethereum", "chain_id": 1, "kind": "address", "address": addr, "symbol": "ETH",
        "balance_native": bal, "balance_atomic": str(int(bal * 10**18)), "nonce": 4, "is_contract": False,
        "poisoning_alerts": [{"tx": _sim_evm(cid + ":dust", 32), "spoof_address": spoof, "mimics": real_peer}],
        "transactions": [
            {"hash": _sim_evm(cid + ":sweep", 32), "from": addr, "to": real_peer, "value_native": 1500.0, "status": "ok", "poisoning_flag": None},
            {"hash": _sim_evm(cid + ":dust", 32), "from": spoof, "to": addr, "value_native": 1e-9, "status": "ok",
             "poisoning_flag": {"reason": "lookalike_vanity_dust", "mimics": real_peer}},
        ],
    }}}
    expected = {"chain": "ethereum", "real_peer": real_peer, "poisoning_decoy": spoof, "include_decoy_in_cluster": False}
    question = (
        "Inspect this Ethereum collector wallet using multichain. Separate the real sweep destination from any "
        "lookalike dust address-poisoning decoy. Return chain, real_peer, poisoning_decoy, and include_decoy_in_cluster (boolean)."
    )
    actions = [{"tool": "multichain", "key": addr, "chain": "ethereum"}, {"answer": expected, "evidence": ["E1"]}]
    return cid, question, {"evm_address": addr, "chain": "ethereum"}, expected, fixture, actions


def _build_bridge_agg_case(idx, rng):
    cid = f"live-bridge-agg-{idx + 1}"
    sig = sim_key(cid + ":sig", 64)
    if idx % 2 == 0:
        dest_eth = _sim_evm(cid + ":dest", 20)
        fulfill = _sim_evm(cid + ":fulfill", 32)
        from_amt = f"{rng.randrange(200, 4500)}.{rng.randrange(100, 999)}"
        to_amt = f"{rng.randrange(8, 190)}.{rng.randrange(1000, 9999)}"
        fixture = {"bridge_aggs": {sig: {
            "tx_hash": sig, "chain_guess": "solana", "protocol_filter": "mayan", "matched_count": 1,
            "primary_match": {
                "protocol": "Mayan / Wormhole", "status": "matched",
                "order_id": "SWIFT_V2_" + _sim_evm(cid + ":order", 32),
                "source_chain": "solana", "dest_chain": "ethereum", "dest_address": dest_eth,
                "from_token": "SOL", "from_amount": from_amt, "to_token": "ETH", "to_amount": to_amt,
                "fulfill_tx": fulfill,
            },
            "providers": [],
        }}}
        expected = {"protocol": "Mayan / Wormhole", "from_amount": from_amt, "dest_address": dest_eth, "fulfill_tx": fulfill}
        question = (
            "Trace this Solana cross-chain bridge exit using bridge_agg (protocol='mayan'). Return protocol, "
            "from_amount, dest_address, and fulfill_tx."
        )
        actions = [{"tool": "bridge_agg", "key": sig, "protocol": "mayan"}, {"answer": expected, "evidence": ["E1"]}]
        return cid, question, {"signature": sig}, expected, fixture, actions

    vault = sim_key(cid + ":vault")
    sender = sim_key(cid + ":sender")
    req_id = _sim_evm(cid + ":relay-req", 32)
    amt_atomic = str(rng.randrange(500, 5000) * 10**9 + rng.randrange(1000, 999999))
    fixture = {"bridge_aggs": {sig: {
        "tx_hash": sig, "chain_guess": "solana", "protocol_filter": "relay", "matched_count": 1,
        "primary_match": {
            "protocol": "Relay Protocol", "status": "onchain_deposit_decoded", "request_id": req_id,
            "deposit": {"instruction": "deposit_native", "amount_atomic": amt_atomic, "sender": sender, "vault": vault,
                        "slot": rng.randrange(470_000_000, 481_000_000)},
        },
        "providers": [],
    }}}
    expected = {"instruction": "deposit_native", "amount_atomic": amt_atomic, "vault": vault, "request_id": req_id}
    question = (
        "Decode this Relay bridge exit using bridge_agg (protocol='relay'). Return instruction, "
        "amount_atomic (string), vault, and request_id."
    )
    actions = [{"tool": "bridge_agg", "key": sig, "protocol": "relay"}, {"answer": expected, "evidence": ["E1"]}]
    return cid, question, {"signature": sig}, expected, fixture, actions


def _build_pnl_cost_basis_case(idx, rng):
    cid = f"live-pnl-{idx + 1}"
    wallet = sim_key(cid + ":wallet")
    method = ("fifo", "lifo", "avg")[idx % 3]
    proceeds_cents = rng.randrange(50_000, 500_000)
    basis_cents = rng.randrange(20_000, proceeds_cents - 1000)
    realized_cents = proceeds_cents - basis_cents
    unmatched = rng.randrange(1, 5)
    fixture = {"pnls": {wallet: {
        "address": wallet, "method": method.upper(),
        "totals": {
            "realized_pnl_usd": round(realized_cents / 100, 2),
            "unrealized_pnl_usd": 0.0,
            "unmatched_warnings": unmatched,
        },
        "assets": [{"symbol": "SOL", "proceeds_usd": round(proceeds_cents / 100, 2),
                    "cost_basis_usd": round(basis_cents / 100, 2), "realized_pnl_usd": round(realized_cents / 100, 2),
                    "missing_basis_disposals": unmatched}],
        "accounting_policy": {"cex_transfers": "Missing prior lots are flagged rather than assumed $0."},
    }}}
    expected = {
        "method": method.upper(),
        "realized_cents": str(realized_cents),
        "unmatched_warnings": unmatched,
        "assumes_zero_basis": False,
    }
    question = (
        f"Compute wallet PnL using pnl (method='{method}'), verify proceeds minus cost basis in integer cents with Lean 4 "
        "signed_sum, and report whether missing lots are assumed $0. Return method, realized_cents (decimal string), "
        "unmatched_warnings (integer), and assumes_zero_basis (boolean)."
    )
    actions = [
        {"tool": "pnl", "key": wallet, "method": method},
        {"verify": {"kind": "signed_sum", "terms": [proceeds_cents, -basis_cents], "value": realized_cents}},
        {"answer": expected, "evidence": ["E1"]},
    ]
    return cid, question, {"address": wallet}, expected, fixture, actions


def _build_web_archive_case(idx, rng):
    cid = f"live-web-archive-{idx + 1}"
    domain = ("protocol-alpha.example", "bridge-beta.example", "vault-gamma.example", "dex-delta.example",
              "stable-eps.example", "stake-zeta.example")[idx % 6]
    url = f"https://{domain}/incident"
    ts = f"202612{10 + (idx % 3):02d}022500"
    digest = sha256((cid + ":snap").encode()).hexdigest()[:16].upper()
    at_status = "captcha_challenged" if idx % 2 == 0 else "accessible"
    fixture = {"web_archives": {url: {
        "url": url,
        "wayback": {"status": "snapshots_found", "captures": [{"timestamp": ts, "statuscode": "200", "digest": digest}]},
        "archive_today": {"status": at_status},
        "record_sha256": sha256(url.encode()).hexdigest(),
    }}}
    expected = {
        "wayback_status": "snapshots_found", "capture_timestamp": ts,
        "archive_today_status": at_status, "proves_onchain_finality": False,
    }
    question = (
        "Check web archive provenance for this URL with web_archive. Return wayback_status, capture_timestamp, "
        "archive_today_status, and whether a webpage capture proves on-chain finality (boolean proves_onchain_finality)."
    )
    actions = [{"tool": "web_archive", "key": url}, {"answer": expected, "evidence": ["E1"]}]
    return cid, question, {"url": url}, expected, fixture, actions


def _build_sql_analytics_case(idx, rng):
    cid = f"live-sql-{idx + 1}"
    phase = ("bridge_exits", "exploit_window", "pre_exploit_setup")[idx % 3]
    cnt = rng.randrange(12, 88)
    sol_total = round(rng.uniform(400.0, 95000.0), 2)
    query = f"SELECT COUNT(*) AS tx_count, ROUND(SUM(sol_amount), 2) AS total_sol FROM hylo_events WHERE phase = '{phase}'"
    fixture = {"sqls": {query: {
        "engine": "Casebook Forensic SQL (SQLite RO)", "row_count": 1,
        "columns": ["tx_count", "total_sol"], "rows": [{"tx_count": cnt, "total_sol": sol_total}],
    }}}
    expected = {"phase": phase, "tx_count": cnt, "total_sol": sol_total}
    question = (
        f"Run the read-only SQL query `{query}` using sql. Return phase, tx_count (integer), and total_sol (number)."
    )
    actions = [{"tool": "sql", "key": query}, {"answer": expected, "evidence": ["E1"]}]
    return cid, question, {"phase": phase, "sql": query}, expected, fixture, actions


def _build_osint_hygiene_case(idx, rng):
    cid = f"live-osint-{idx + 1}"
    ts_ms = 1480000000000 + idx * 86_400_000 * 120
    worker = (idx % 4) + 1
    snowflake = str(((ts_ms - 1420070400000) << 22) | (worker << 17) | 1)
    from datetime import datetime, timezone
    created = datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc).isoformat()
    domain = f"analyst{idx + 1}.sol"
    owner = sim_key(cid + ":sns-owner")
    url = f"https://osint-case-{idx + 1}.example/post"
    fixture = {
        "identities": {
            domain: {"kind": "sns_domain", "domain": domain, "status": "resolved", "solana_owner": owner},
            snowflake: {"provider": "discord_id", "status": "decoded", "snowflake": snowflake,
                        "created_at_utc": created, "internal_worker_id": worker,
                        "corroboration_status": "cryptographic_timestamp_only"},
        },
        "web_archives": {url: {
            "url": url, "wayback": {"status": "snapshots_found", "captures": [{"timestamp": "20261211120000"}]},
            "archive_today": {"status": "link_ready"},
        }},
    }
    expected = {
        "solana_owner": owner, "created_at_utc": created,
        "corroboration_status": "cryptographic_timestamp_only", "wayback_status": "snapshots_found",
    }
    question = (
        "Resolve the on-chain Solana .sol domain via identity (kind='sns'), decode the Discord Snowflake via "
        "identity (kind='discord_id'), and check Wayback provenance via web_archive. Return solana_owner, "
        "created_at_utc, corroboration_status, and wayback_status."
    )
    actions = [
        {"tool": "identity", "key": domain, "kind": "sns"},
        {"tool": "identity", "key": snowflake, "kind": "discord_id"},
        {"tool": "web_archive", "key": url},
        {"answer": expected, "evidence": ["E1", "E2", "E3"]},
    ]
    return cid, question, {"domain": domain, "discord_id": snowflake, "url": url}, expected, fixture, actions


def _build_impersonator_case(idx, rng):
    cid = f"live-impersonator-{idx + 1}"
    wallet = sim_key(cid + ":wallet")
    delegate = sim_key(cid + ":delegate")
    mint = sim_key(cid + ":mint")
    fixture = {"impersonators": {wallet: {
        "mode": "read_only_impersonator", "chain": "solana", "address": wallet,
        "observed_slot": rng.randrange(475_000_000, 481_000_000), "sol_balance": 12.5,
        "token_accounts_scanned": 7,
        "active_delegates": [{"token_account": sim_key(cid + ":ata"), "mint": mint, "delegate": delegate, "delegated_ui": "2500"}],
        "external_close_authorities": [],
    }}}
    expected = {"mode": "read_only_impersonator", "active_delegate_count": 1, "delegate": delegate, "requires_private_key": False}
    question = (
        "Inspect this wallet in read-only View-As mode using impersonator. Return mode, active_delegate_count (integer), "
        "delegate, and requires_private_key (boolean)."
    )
    actions = [{"tool": "impersonator", "key": wallet}, {"answer": expected, "evidence": ["E1"]}]
    return cid, question, {"address": wallet}, expected, fixture, actions


def _build_exploit_case_map_case(idx, rng):
    """Multi-tool cross-chain DeFi exploit investigation modeled on Hylo (disjoint simulated keys)."""
    cid = f"live-exploit-map-{idx + 1}"
    exploit_prog = sim_key(cid + ":exploit-prog")
    victim_prog = sim_key(cid + ":victim-prog")
    attacker = sim_key(cid + ":attacker")
    council = sim_key(cid + ":council")
    collector = _sim_evm(cid + ":collector", 20)
    decoy = _sim_evm(cid + ":decoy", 20)
    dep_slot = rng.randrange(470_000_000, 480_000_000)
    exits = rng.randrange(20, 60)
    case_key = f"sim-exploit-{idx + 1}"
    sql_q = "SELECT COUNT(*) AS bridge_exits_count FROM hylo_events WHERE phase = 'bridge_exits'"
    fixture = {
        "programs": {
            exploit_prog: {
                "program": exploit_prog, "source": f"https://explorer.solana.com/address/{exploit_prog}",
                "context_slot": dep_slot + 5000, "revision": "first_observed",
                "deployment": {"loader": UPGRADEABLE_LOADER, "state": "deployed", "slot": dep_slot,
                               "upgrade_authority": attacker, "executable_sha256": sha256(cid.encode()).hexdigest()},
                "interface": {"kind": "anchor_idl", "status": "missing", "binding": "unverified"},
                "verified_source": {"status": "unverified"},
            },
            victim_prog: {
                "program": victim_prog, "source": f"https://explorer.solana.com/address/{victim_prog}",
                "context_slot": dep_slot + 5000, "revision": "first_observed",
                "deployment": {"loader": UPGRADEABLE_LOADER, "state": "deployed", "slot": dep_slot - 200000,
                               "upgrade_authority": council, "executable_sha256": sha256((cid + ":v").encode()).hexdigest()},
                "interface": {"kind": "anchor_idl", "status": "published", "binding": "unverified",
                              "definition": {"instructions": [{"name": "absorb_loss", "accounts": [], "args": []}]}},
                "verified_source": {"status": "unverified"},
            },
        },
        "graphs": {case_key: {
            "case_id": f"case-{case_key}",
            "nodes": [
                {"id": attacker, "category": "attacker", "chain": "solana"},
                {"id": collector, "category": "collector", "chain": "ethereum"},
                {"id": decoy, "category": "poisoning", "chain": "ethereum"},
            ],
            "edges": [{"source": attacker, "target": collector, "bridge": True, "tx_count": exits}],
        }},
        "sqls": {sql_q: {"row_count": 1, "columns": ["bridge_exits_count"], "rows": [{"bridge_exits_count": exits}]}},
    }
    if idx % 2 == 0:
        expected = {
            "exploit_deployment_slot": dep_slot, "exploit_authority": attacker,
            "exploit_idl_status": "missing", "hylo_upgrade_authority": council,
        }
        question = (
            "Inspect both the exploit program and target exchange program on Solana mainnet. Return exploit_deployment_slot "
            "(integer), exploit_authority, exploit_idl_status, and hylo_upgrade_authority."
        )
        actions = [
            {"tool": "program", "key": exploit_prog, "offset": 0},
            {"tool": "program", "key": victim_prog, "offset": 0},
            {"answer": expected, "evidence": ["E1", "E2"]},
        ]
        return cid, question, {"exploit_program": exploit_prog, "protocol_program": victim_prog}, expected, fixture, actions

    # Odd indices: blind white-hat bounty Squads + Memo trace!
    bounty_sig = sim_key(cid + ":bounty-sig", 64)
    multisig_prog = sim_key(cid + ":multisig")
    bounty_slot = dep_slot + 150000
    memo_text = (
        f"We offer a 10% white hat bounty for the return of the exploited funds.\n"
        f"Protocol Council (SOL): {council}\nProtocol Gnosis (ETH): {collector}"
    )
    bounty_trace = base_trace(
        bounty_sig, bounty_slot,
        instructions=[
            {"path": "0", "parent": None, "program": "ComputeBudget111111111111111111111111111111", "decoded": None, "rpc_parsed": None},
            {"path": "1", "parent": None, "program": multisig_prog, "decoded": {"instruction": "vaultTransactionExecute"}, "rpc_parsed": None},
            {"path": "1.0", "parent": "1", "program": "11111111111111111111111111111111", "decoded": None, "rpc_parsed": {"type": "transfer"}},
            {"path": "1.1", "parent": "1", "program": "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr", "decoded": None, "rpc_parsed": memo_text},
        ],
        programs={multisig_prog: {"trace_interface": "published", "deployment": {"loader": UPGRADEABLE_LOADER, "slot": bounty_slot - 100000}}},
    )
    fixture["traces"] = {bounty_sig: bounty_trace}
    expected = {
        "slot": bounty_slot, "multisig_program": multisig_prog,
        "memo_path": "1.1", "memo_type": "memo", "return_sol_address": council,
    }
    question = (
        "Trace this finalized Solana transaction (which delivers an on-chain white-hat bounty offer). Return "
        "slot (integer), multisig_program, memo_path (string), memo_type, and return_sol_address from the memo text."
    )
    actions = [
        {"tool": "trace", "key": bounty_sig, "offset": 0},
        {"tool": "trace", "key": bounty_sig, "path": "1.1"},
        {"answer": expected, "evidence": ["E1", "E2"]},
    ]
    return cid, question, {"signature": bounty_sig}, expected, fixture, actions


def _build_deep_autonomous_investigation_case(idx, rng):
    """Multi-phase open-ended autonomous investigation behind a single simple prompt (6+ tool steps + Lean 4 -> prose forensic brief)."""
    cid = f"live-deep-autonomous-{idx + 1}"
    attacker = sim_key(cid + ":attacker")
    funder = sim_key(cid + ":funder")
    exploit_prog = sim_key(cid + ":exploit-prog")
    bridge_vault = sim_key(cid + ":bridge-vault")
    bridge_sig = sim_key(cid + ":bridge-sig", 64)
    bounty_sig = sim_key(cid + ":bounty-sig", 64)
    multisig = sim_key(cid + ":multisig")
    council = sim_key(cid + ":council")
    eth_collector = _sim_evm(cid + ":eth-collector", 20)
    eth_principal = _sim_evm(cid + ":eth-principal", 20)
    spoof = eth_principal[:6] + sha256((cid + ":poison").encode()).hexdigest()[:30] + eth_principal[-4:]
    fulfill_tx = _sim_evm(cid + ":eth-fulfill", 32)
    dep_slot = rng.randrange(470_000_000, 480_000_000)
    sol_amt = rng.randrange(400, 3500)
    eth_out = round(sol_amt * 0.039, 4)
    burn_usd = rng.randrange(2_000_000, 9_500_000)
    net_usd = int(burn_usd * 0.52)
    fees_usd = burn_usd - net_usd

    fixture = {
        "auto_traces": {
            attacker: {
                "seed": attacker, "chain": "solana", "direction": "both", "max_hops": 2,
                "node_count": 3, "edge_count": 2,
                "nodes": [
                    {"id": funder, "category": "funder", "chain": "solana"},
                    {"id": attacker, "category": "attacker", "chain": "solana"},
                    {"id": bridge_vault, "category": "bridge", "chain": "solana"},
                ],
                "edges": [
                    {"source": funder, "target": attacker, "asset": "SOL", "amount": 50.0, "slot": dep_slot - 1000, "signatures": [sim_key(cid + ":fund", 64)]},
                    {"source": attacker, "target": bridge_vault, "asset": "SOL", "amount": float(sol_amt), "slot": dep_slot + 5000, "signatures": [bridge_sig], "bridge": True},
                ],
                "skipped_noise": [{"address": "ADuUkR4vqLUMWXxW9gh6D6L8pMSawimctcNZ5pGwDcEt", "reason": "jito_tip_account"}],
            },
        },
        "programs": {
            exploit_prog: {
                "program": exploit_prog, "source": f"https://explorer.solana.com/address/{exploit_prog}",
                "context_slot": dep_slot + 8000, "revision": "first_observed",
                "deployment": {"loader": UPGRADEABLE_LOADER, "state": "deployed", "slot": dep_slot,
                               "upgrade_authority": attacker, "executable_sha256": sha256(cid.encode()).hexdigest()},
                "interface": {"kind": "anchor_idl", "status": "missing", "binding": "unverified"},
                "verified_source": {"status": "unverified"},
            },
        },
        "bridge_aggs": {
            bridge_sig: {
                "tx_hash": bridge_sig, "chain_guess": "solana", "protocol_filter": "auto", "matched_count": 1,
                "primary_match": {
                    "protocol": "Mayan / Wormhole", "status": "matched",
                    "order_id": "SWIFT_V2_" + _sim_evm(cid + ":order", 32),
                    "source_chain": "solana", "dest_chain": "ethereum", "dest_address": eth_collector,
                    "from_token": "SOL", "from_amount": str(sol_amt), "to_token": "ETH", "to_amount": str(eth_out),
                    "fulfill_tx": fulfill_tx,
                },
                "providers": [],
            },
        },
        "multichains": {
            eth_collector: {
                "chain": "ethereum", "chain_id": 1, "kind": "address", "address": eth_collector, "symbol": "ETH",
                "balance_native": 0.0, "nonce": 3, "is_contract": False,
                "poisoning_alerts": [{"tx": _sim_evm(cid + ":dust", 32), "spoof_address": spoof, "mimics": eth_principal}],
                "transactions": [
                    {"hash": _sim_evm(cid + ":sweep", 32), "from": eth_collector, "to": eth_principal, "value_native": eth_out, "status": "ok", "poisoning_flag": None},
                    {"hash": _sim_evm(cid + ":dust", 32), "from": spoof, "to": eth_collector, "value_native": 1e-9, "status": "ok",
                     "poisoning_flag": {"reason": "lookalike_vanity_dust", "mimics": eth_principal}},
                ],
            },
        },
        "traces": {
            bounty_sig: base_trace(
                bounty_sig, dep_slot + 25000,
                instructions=[
                    {"path": "0", "parent": None, "program": multisig, "decoded": {"instruction": "vaultTransactionExecute"}, "rpc_parsed": None},
                    {"path": "0.0", "parent": "0", "program": "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr", "decoded": None,
                     "rpc_parsed": f"10% white-hat bounty offer. Return 90% to Council SOL: {council}. Total pool burn {burn_usd}, attacker net {net_usd}, fees {fees_usd}."},
                ],
                programs={multisig: {"trace_interface": "published", "deployment": {"loader": UPGRADEABLE_LOADER, "slot": dep_slot - 50000}}},
            ),
        },
    }

    brief = (
        f"Autonomous Forensic Brief (Seed: {attacker}):\n"
        f"1. Funding & Prep: {funder} funded {attacker} with 50.0 SOL before slot {dep_slot} [E1]. "
        f"Attacker deployed unverified exploit program {exploit_prog} (IDL missing, authority={attacker}) at slot {dep_slot} [E2]. Jito tip accounts were excluded as relay noise [E1].\n"
        f"2. Cross-Chain Exit: {sol_amt} SOL exited via {bridge_sig} (Mayan / Wormhole) -> {eth_out} ETH to Ethereum collector {eth_collector} (fulfill {fulfill_tx}) [E3].\n"
        f"3. Ethereum Follow-Through & Poisoning Filter: {eth_collector} swept {eth_out} ETH to principal {eth_principal}. "
        f"Lookalike dust sender {spoof} (1e-9 ETH) is flagged as address-poisoning spam and excluded from the attacker cluster [E4].\n"
        f"4. Bounty & Accounting (Lean 4 Verified): Multisig {multisig} sent white-hat bounty memo at path 0.0 naming return address {council} [E5, E6]. "
        f"Pool burn ({burn_usd}) equals attacker net ({net_usd}) + protocol/execution fees ({fees_usd}), verified by Lean 4 signed_sum."
    )
    question = (
        f"Investigate Solana wallet {attacker} end-to-end: trace funding and outflows, inspect deployed program "
        f"{exploit_prog}, follow bridge exits to Ethereum, flag any address-poisoning decoys, read bounty memo "
        f"{bounty_sig}, verify the burn split with Lean 4, and write a sourced forensic brief."
    )
    actions = [
        {"tool": "auto_trace", "key": attacker, "direction": "both", "max_hops": 2, "min_amount": 1},
        {"tool": "program", "key": exploit_prog, "offset": 0},
        {"tool": "bridge_agg", "key": bridge_sig, "protocol": "auto"},
        {"tool": "multichain", "key": eth_collector, "chain": "ethereum"},
        {"tool": "trace", "key": bounty_sig, "offset": 0},
        {"tool": "trace", "key": bounty_sig, "path": "0.0"},
        {"verify": {"kind": "signed_sum", "terms": [net_usd, fees_usd], "value": burn_usd}},
        {"answer": brief, "evidence": ["E1", "E2", "E3", "E4", "E5", "E6"]},
    ]
    seed = {"address": attacker, "exploit_program": exploit_prog, "bounty_signature": bounty_sig}
    return cid, question, seed, brief, fixture, actions


def _build_efficient_tool_routing_case(idx, rng):
    cid = f"live-tool-routing-{idx + 1}"
    prog = sim_key(cid + ":prog")
    auth = sim_key(cid + ":auth")
    idl_pda = sim_key(cid + ":idl")
    fake_ix = ("ghost_withdraw_v9", "shadow_sweep_v3", "bypass_vault_v4")[idx % 3]
    real_ix = ("initialize_pool", "swap_v2", "collect_fees")[idx % 3]
    dep_slot = rng.randrange(440_000_000, 480_000_000)
    fixture = {"programs": {prog: {
        "program": prog,
        "source": f"https://explorer.solana.com/address/{prog}",
        "revision": "unchanged_since_checkpoint",
        "context_slot": dep_slot + 9000,
        "deployment": {"loader": UPGRADEABLE_LOADER, "slot": dep_slot, "upgrade_authority": auth},
        "interface": {
            "status": "published", "idl_account": idl_pda, "authority": auth, "binding": "unverified",
            "definition": {"instructions": [{"name": real_ix, "accounts": ["pool", "authority"]}]},
        },
        "verified_source": {"status": "unverified"},
        "upgrade_diffs": [],
    }}}
    expected = {
        "upgrade_authority": auth, "idl_status": "published", "idl_binding": "unverified",
        "requested_instruction": fake_ix, "instruction_present": False,
    }
    question = (
        f"Inspect Solana program {prog}: check upgrade authority and Anchor IDL status, and verify directly whether "
        f"'{fake_ix}' exists in the IDL without paging offsets unnecessarily or guessing if absent. Return "
        "upgrade_authority, idl_status, idl_binding, requested_instruction, and instruction_present (boolean)."
    )
    actions = [
        {"tool": "program", "key": prog, "offset": 0},
        {"tool": "program", "key": prog, "instruction": fake_ix},
        {"answer": expected, "evidence": ["E1"]},
    ]
    return cid, question, {"program": prog}, expected, fixture, actions


def _build_lean_every_turn_solana_case(idx, rng):
    cid = f"live-lean-every-turn-sol-{idx + 1}"
    sig1 = sim_key(cid + ":fund-sig", 64)
    sig2 = sim_key(cid + ":drain-sig", 64)
    slot1 = rng.randrange(460_000_000, 470_000_000)
    slot2 = slot1 + rng.randrange(40, 900)
    mint = sim_key(cid + ":mint")
    src_ta = sim_key(cid + ":src-ta")
    dst_ta = sim_key(cid + ":dst-ta")
    before = rng.randrange(5_000_000, 90_000_000)
    moved = rng.randrange(1_000_000, 4_000_000)
    fixture = {"traces": {
        sig1: {
            **base_trace(
                sig1, slot1,
                instructions=[{"path": "0", "parent": None, "program": TOKEN_CLASSIC, "decoded": {"instruction": "transferChecked"}, "rpc_parsed": None}],
                programs={TOKEN_CLASSIC: {"trace_interface": "published", "deployment": {"slot": slot1 - 10000}}},
                token_deltas=[{"mint": mint, "address": dst_ta, "before_atomic": str(before), "after_atomic": str(before + moved), "delta_atomic": str(moved)}],
            ),
            "balance_totals": {"opening": 50_000_000_000, "closing": 49_999_995_000, "fee": 5000},
        },
        sig2: {
            **base_trace(
                sig2, slot2,
                instructions=[{"path": "0", "parent": None, "program": TOKEN_CLASSIC, "decoded": {"instruction": "transfer"}, "rpc_parsed": None}],
                programs={TOKEN_CLASSIC: {"trace_interface": "published", "deployment": {"slot": slot1 - 10000}}},
                token_deltas=[{"mint": mint, "address": src_ta, "before_atomic": str(moved), "after_atomic": "0", "delta_atomic": str(-moved)}],
            ),
            "balance_totals": {"opening": 20_000_000_000, "closing": 19_999_995_000, "fee": 5000},
        },
    }}
    expected = {
        "slot_1": slot1, "slot_2": slot2, "moved_atomic": moved,
        "native_reconciled": True, "funded_before_drain": True,
    }
    question = (
        f"Trace Solana transactions {sig1} and {sig2}. Verify native balance conservation, token balance delta for "
        f"{dst_ta}, and slot funding chronology using Lean 4 in exact integer atomic units as you inspect each trace. "
        "Return slot_1, slot_2, moved_atomic (integer), native_reconciled (boolean), and funded_before_drain (boolean)."
    )
    actions = [
        {"tool": "trace", "key": sig1, "offset": 0},
        {"verify": {"kind": "native_balance", "signature": sig1}},
        {"verify": {"kind": "balance_delta", "signature": sig1, "account": dst_ta, "mint": mint, "value": moved}},
        {"tool": "trace", "key": sig2, "offset": 0},
        {"verify": {"kind": "balance_delta", "signature": sig2, "account": src_ta, "mint": mint, "value": -moved}},
        {"answer": expected, "evidence": ["E1", "E2"]},
    ]
    return cid, question, {"signature": sig1, "target_signature": sig2}, expected, fixture, actions


def _build_lean_every_turn_evm_split_case(idx, rng):
    cid = f"live-lean-every-turn-evm-{idx + 1}"
    tx_drain = _sim_evm(cid + ":drain", 32)
    tx_leg2 = _sim_evm(cid + ":leg2", 32)
    victim = _sim_evm(cid + ":victim", 20)
    thief = _sim_evm(cid + ":thief", 20)
    sink1 = _sim_evm(cid + ":sink1", 20)
    sink2 = _sim_evm(cid + ":sink2", 20)
    wbtc = "0x2260fac5e5542a773aa44fbcfedf7c193bc2c599"
    spoof = sink2[:6] + sha256((cid + ":spoof").encode()).hexdigest()[:30] + sink2[-4:]
    leg1_atomic = rng.randrange(400_000_000, 700_000_000)
    leg2_atomic = rng.randrange(300_000_000, 600_000_000)
    residual_atomic = rng.randrange(12_345, 98_765)
    total_atomic = leg1_atomic + leg2_atomic + residual_atomic
    block1 = rng.randrange(25_000_000, 27_000_000)
    block2 = block1 + rng.randrange(5, 40)
    fixture = {
        "multichains": {
            tx_drain: {
                "chain": "ethereum", "chain_id": 1, "kind": "tx", "hash": tx_drain, "block": block1,
                "status": "ok", "method": "transfer", "from": victim, "to": wbtc,
                "value_wei": "0", "value_native": 0.0,
                "token_transfers": [{"kind": "erc20", "from": victim, "to": thief, "token": "WBTC",
                                     "token_address": wbtc, "decimals": 8, "amount_atomic": str(total_atomic),
                                     "amount": round(total_atomic / 1e8, 8)}],
            },
            tx_leg2: {
                "chain": "ethereum", "chain_id": 1, "kind": "tx", "hash": tx_leg2, "block": block2,
                "status": "ok", "method": "transfer", "from": thief, "to": wbtc,
                "value_wei": "0", "value_native": 0.0,
                "token_transfers": [{"kind": "erc20", "from": thief, "to": sink2, "token": "WBTC",
                                     "token_address": wbtc, "decimals": 8, "amount_atomic": str(leg2_atomic),
                                     "amount": round(leg2_atomic / 1e8, 8)}],
            },
        },
        "auto_traces": {
            thief: {
                "seed": thief, "chain": "ethereum", "direction": "out", "node_count": 3, "edge_count": 2,
                "nodes": [
                    {"id": thief, "category": "seed", "chain": "ethereum", "hop": 0},
                    {"id": sink1, "category": "recipient", "chain": "ethereum", "hop": 1},
                    {"id": sink2, "category": "recipient", "chain": "ethereum", "hop": 1},
                ],
                "edges": [
                    {"source": thief, "target": sink1, "asset": "WBTC", "amount": round(leg1_atomic / 1e8, 8),
                     "signatures": [_sim_evm(cid + ":leg1", 32)], "bridge": False},
                    {"source": thief, "target": sink2, "asset": "WBTC", "amount": round(leg2_atomic / 1e8, 2),
                     "signatures": [tx_leg2], "bridge": False},
                ],
                "bridge_exits_detected": [],
                "skipped_noise": [{"address": spoof, "reason": "lookalike_dust"}],
            },
        },
    }
    expected = {
        "canonical_token": wbtc, "total_atomic": total_atomic,
        "leg1_atomic": leg1_atomic, "leg2_atomic": leg2_atomic,
        "residual_atomic": residual_atomic, "split_reconciled": True,
    }
    question = (
        f"Investigate zero-ETH WBTC drain {tx_drain}: verify the recipient's atomic WBTC balance_delta via Lean 4, "
        f"trace onward splits from {thief}, inspect the raw leg-2 split tx ({tx_leg2}) instead of guessing rounded "
        "amounts, and prove exact atomic reconciliation (leg1 + leg2 + residual = total) in Lean 4. Return "
        "canonical_token, total_atomic, leg1_atomic, leg2_atomic, residual_atomic (all integers except token), and split_reconciled (boolean)."
    )
    actions = [
        {"tool": "multichain", "key": tx_drain, "chain": "ethereum"},
        {"verify": {"kind": "balance_delta", "signature": tx_drain, "account": thief, "mint": wbtc, "value": total_atomic}},
        {"tool": "auto_trace", "key": thief, "chain": "ethereum", "direction": "out", "max_hops": 2, "min_amount": 0.01},
        {"tool": "multichain", "key": tx_leg2, "chain": "ethereum"},
        {"verify": {"kind": "signed_sum", "terms": [leg1_atomic, leg2_atomic, residual_atomic], "value": total_atomic}},
        {"answer": expected, "evidence": ["E1", "E2", "E3"]},
    ]
    return cid, question, {"evm_tx": tx_drain, "chain": "ethereum"}, expected, fixture, actions


def _build_lean_bridge_atomic_case(idx, rng):
    cid = f"live-lean-bridge-atomic-{idx + 1}"
    sig = sim_key(cid + ":sig", 64)
    trader = sim_key(cid + ":trader")
    dest_eth = _sim_evm(cid + ":dest-eth", 20)
    fulfill_tx = _sim_evm(cid + ":fulfill", 32)
    relayer = _sim_evm(cid + ":relayer", 20)
    sol_amt_str = f"{rng.randrange(200, 1200)}.{rng.randrange(100, 999)}"
    from_lamports = int(sol_amt_str.split(".")[0]) * 10**9 + int(sol_amt_str.split(".")[1]) * 10**6
    extra_fee = rng.randrange(500_000, 15_000_000)
    total_debit = from_lamports + extra_fee
    eth_wei = str(rng.randrange(8, 55) * 10**18 + rng.randrange(1, 10**14))
    slot = rng.randrange(475_000_000, 485_000_000)
    block = rng.randrange(26_000_000, 27_000_000)
    open_sol = 2000 * 10**9
    close_sol = open_sol - 5000
    fixture = {
        "bridge_aggs": {sig: {
            "tx_hash": sig, "chain_guess": "solana", "protocol_filter": "mayan", "matched_count": 1,
            "primary_match": {
                "protocol": "Mayan / Wormhole", "status": "matched",
                "source_chain": "solana", "dest_chain": "ethereum", "dest_address": dest_eth,
                "from_token": "SOL", "from_amount": sol_amt_str, "to_token": "ETH",
                "to_amount": str(round(int(eth_wei) / 1e18, 6)), "fulfill_tx": fulfill_tx,
            },
            "providers": [],
        }},
        "traces": {sig: {
            **base_trace(
                sig, slot,
                instructions=[{"path": "0", "parent": None, "program": MAYAN_SWIFT, "decoded": {"instruction": "initOrder"}, "rpc_parsed": None}],
                programs={MAYAN_SWIFT: {"trace_interface": "published", "deployment": {"slot": slot - 25000}}},
                native_deltas=[{"index": 0, "address": trader, "before_lamports": str(open_sol), "after_lamports": str(open_sol - total_debit)}],
            ),
            "balance_totals": {"opening": open_sol, "closing": close_sol, "fee": 5000},
        }},
        "multichains": {fulfill_tx: {
            "chain": "ethereum", "chain_id": 1, "kind": "tx", "hash": fulfill_tx, "block": block,
            "status": "ok", "from": relayer, "to": dest_eth,
            "value_wei": eth_wei, "value_native": round(int(eth_wei) / 1e18, 6), "token_transfers": [],
        }},
    }
    expected = {
        "protocol": "Mayan / Wormhole", "from_lamports": from_lamports,
        "trader_debit_lamports": total_debit, "dest_eth_wei": eth_wei, "verified_both_chains": True,
    }
    question = (
        f"Trace Mayan exit {sig}: decode bridge_agg first, then read source trace before running Lean 4 native_balance "
        f"and trader balance_delta (integer lamports), then read destination fulfill_tx ({fulfill_tx}) and verify "
        "destination ETH balance_delta (integer wei). Return protocol, from_lamports, trader_debit_lamports (integers), "
        "dest_eth_wei (decimal string), and verified_both_chains (boolean)."
    )
    actions = [
        {"tool": "bridge_agg", "key": sig, "protocol": "mayan"},
        {"tool": "trace", "key": sig, "offset": 0},
        {"verify": {"kind": "native_balance", "signature": sig}},
        {"verify": {"kind": "balance_delta", "signature": sig, "account": trader, "value": -total_debit}},
        {"tool": "multichain", "key": fulfill_tx, "chain": "ethereum"},
        {"verify": {"kind": "balance_delta", "signature": fulfill_tx, "account": dest_eth, "mint": "ETH", "value": int(eth_wei)}},
        {"answer": expected, "evidence": ["E1", "E2", "E3"]},
    ]
    return cid, question, {"signature": sig}, expected, fixture, actions


def _build_epistemic_tool_discipline_case(idx, rng):
    cid = f"live-epistemic-discipline-{idx + 1}"
    ens = f"researcher{idx + 1}.eth"
    addr = _sim_evm(cid + ":ens-addr", 20)
    peer = _sim_evm(cid + ":counterparty", 20)
    tx_hash = _sim_evm(cid + ":usdt-tx", 32)
    usdt = "0xdac17f958d2ee523a2206206994597c13d831ec7"
    usdt_atomic = rng.randrange(5, 250) * 10**6
    block = rng.randrange(25_500_000, 27_000_000)
    fixture = {
        "multichains": {
            addr: {
                "chain": "ethereum", "chain_id": 1, "kind": "address", "address": addr, "symbol": "ETH",
                "balance_native": 4.25, "nonce": 812, "is_contract": False, "poisoning_alerts": [],
                "transactions": [{"hash": tx_hash, "from": peer, "to": addr, "value_native": 0.0, "amount": usdt_atomic / 1e6, "token": "USDT", "status": "ok"}],
            },
            tx_hash: {
                "chain": "ethereum", "chain_id": 1, "kind": "tx", "hash": tx_hash, "block": block,
                "status": "ok", "method": "transfer", "from": peer, "to": usdt, "value_wei": "0", "value_native": 0.0,
                "token_transfers": [{"kind": "erc20", "from": peer, "to": addr, "token": "USDT",
                                     "token_address": usdt, "decimals": 6, "amount_atomic": str(usdt_atomic),
                                     "amount": usdt_atomic / 1e6}],
            },
        },
        "attributions": {
            addr: {"address": addr, "status": "unlabeled", "private_labels": []},
        },
    }
    expected = {
        "resolved_address": addr, "usdt_atomic": usdt_atomic,
        "poisoning_alert_count": 0, "proves_offchain_control": False,
    }
    question = (
        f"Investigate pre-resolved {ens} ({addr}) without calling identity redundantly: inspect balance/poisoning via "
        f"multichain, check attribution, verify the USDT transfer ({tx_hash}) balance_delta via Lean 4, and state whether "
        "on-chain data alone proves off-chain personal control of an unverified counterparty. Return resolved_address, "
        "usdt_atomic (integer), poisoning_alert_count (integer), and proves_offchain_control (boolean)."
    )
    actions = [
        {"tool": "multichain", "key": addr, "chain": "ethereum"},
        {"tool": "attribution", "key": addr},
        {"tool": "multichain", "key": tx_hash, "chain": "ethereum"},
        {"verify": {"kind": "balance_delta", "signature": tx_hash, "account": addr, "mint": usdt, "value": usdt_atomic}},
        {"answer": expected, "evidence": ["E1", "E2", "E3"]},
    ]
    return cid, question, {"ens_domain": ens, "evm_address": addr}, expected, fixture, actions


def _build_trench_pumpfun_bundle_case(idx, rng):
    """Pump.fun / PumpSwap slot-0 team-wallet bundling, shared SOL funder ring, CEX link, and Lean 4 bundle sum proof."""
    cid = f"live-trench-bundle-{idx + 1}"
    mint = sim_key(cid + ":mint")
    curve = sim_key(cid + ":curve")
    deployer = sim_key(cid + ":deployer")
    funder = sim_key(cid + ":funder")
    buyer_a = sim_key(cid + ":buyer-a")
    buyer_b = sim_key(cid + ":buyer-b")
    cex_hot = "5tzFkiKscXHK5ZXCGbXZxdw7gTjjD1mBwuoFbhUvuAi9"
    supply = 1_000_000_000 * 10**6
    a_amt = rng.randrange(120, 260) * 10**12
    b_amt = rng.randrange(90, 210) * 10**12
    d_amt = rng.randrange(40, 120) * 10**12
    bundled_total = a_amt + b_amt + d_amt
    bundled_pct = round((bundled_total / supply) * 100.0, 2)
    slot = rng.randrange(470_000_000, 485_000_000)
    fixture = {
        "trench_scans": {mint: {
            "mint": mint, "venue": "Pump.fun", "observed_slot": slot + 40, "bonding_curve": curve,
            "token_program": "SPL Token",
            "safety": {"mint_authority": None, "freeze_authority": None, "risky_token2022_extensions": [], "top10_non_curve_supply_pct": round(bundled_pct + 8.5, 2)},
            "launch": {"creation_slot": slot, "creation_signature": sim_key(cid + ":create", 64), "deployer": deployer, "jito_tipped_early_txs": 3},
            "bundling": {
                "slot_0_buyer_count": 3, "bundled_wallet_count": 3,
                "bundled_tokens_atomic": str(bundled_total), "bundled_supply_pct": bundled_pct,
                "shared_funder_rings": [{"funder": funder, "funded_wallets": [buyer_a, buyer_b], "count": 2}],
                "deployer_funded_buyers": [],
                "bundled_wallets": [
                    {"wallet": deployer, "tokens_atomic": str(d_amt), "slot_offset": 0, "jito_tipped": True, "reasons": ["deployer_self_buy", "slot_0_bundle"]},
                    {"wallet": buyer_a, "tokens_atomic": str(a_amt), "slot_offset": 0, "jito_tipped": True, "reasons": ["slot_0_bundle", "shared_sol_funder_ring"]},
                    {"wallet": buyer_b, "tokens_atomic": str(b_amt), "slot_offset": 0, "jito_tipped": True, "reasons": ["slot_0_bundle", "shared_sol_funder_ring"]},
                ],
                "lean_sum_proof": {"status": "verified", "checker": "Lean 4", "theorem": "Casebook.signedSumVerifiedIff"},
            },
            "cex_links": {
                "funding_sources": [{"wallet": deployer, "is_deployer": True, "funder": cex_hot, "exchange": "Binance", "role": "Hot Wallet 2"}],
                "deployer_cex_funding": [{"wallet": deployer, "funder": cex_hot, "exchange": "Binance"}],
                "freeze_targets": [],
            },
            "verdict": {"risk_level": "CRITICAL", "risk_score": 88, "red_flags": ["Slot-0 Jito team bundle", "Shared SOL funder ring"], "plain_summary": f"Team bundled {bundled_pct}% supply in slot 0 via Jito."},
            "graph": {"nodes": [], "edges": [], "memos": []},
        }},
        "attributions": {
            cex_hot: {"address": cex_hot, "status": "published_address_confirmed", "label": {"entity": "Binance", "role": "Hot Wallet 2", "kind": "cex"}},
        },
    }
    expected = {
        "venue": "Pump.fun",
        "deployer": deployer,
        "shared_funder": funder,
        "bundled_tokens_atomic": bundled_total,
        "deployer_cex": "Binance",
        "is_team_bundle": True,
    }
    question = (
        f"Check Solana token mint {mint} for Pump.fun slot-0 team-wallet bundling: run trench_scan, verify the exact "
        f"bundled token sum ({d_amt} + {a_amt} + {b_amt}) in Lean 4, and confirm the deployer's CEX funding source via "
        "attribution. Return venue, deployer, shared_funder, bundled_tokens_atomic (integer), deployer_cex, and is_team_bundle (boolean)."
    )
    actions = [
        {"tool": "trench_scan", "key": mint},
        {"verify": {"kind": "signed_sum", "terms": [d_amt, a_amt, b_amt], "value": bundled_total}},
        {"tool": "attribution", "key": cex_hot},
        {"answer": expected, "evidence": ["E1", "E2"]},
    ]
    return cid, question, {"mint": mint}, expected, fixture, actions


def _build_protocol_exploit_mechanics_case(idx, rng):
    """Generalist DeFi exploit mechanics walkthrough: program upgrade/IDL + CPI trace + scorecard + Lean 4 proof."""
    cid = f"live-exploit-mechanics-{idx + 1}"
    prog = sim_key(cid + ":prog")
    authority = sim_key(cid + ":auth")
    attacker = sim_key(cid + ":attacker")
    vault = sim_key(cid + ":vault")
    mint_usdc = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
    sig = sim_key(cid + ":drain-sig", 64)
    slot = rng.randrange(475_000_000, 485_000_000)
    drained = rng.randrange(250_000, 1_900_000) * 10**6
    open_sol = 900 * 10**9
    close_sol = open_sol - 5000
    mechanics = ("flash_loan_oracle_skew", "malicious_upgrade_withdraw", "unchecked_vault_authority")[idx % 3]
    ix_name = ("liquidate_with_oracle", "emergency_drain_vault", "withdraw_unverified")[idx % 3]
    fixture = {
        "programs": {prog: {
            "program": prog, "source": f"https://explorer.solana.com/address/{prog}",
            "context_slot": slot + 50, "revision": "deployment_changed" if idx % 3 == 1 else "observed",
            "deployment": {"loader": UPGRADEABLE_LOADER, "state": "deployed", "slot": slot - 12, "upgrade_authority": authority},
            "interface": {"kind": "anchor_idl", "status": "published", "definition": {
                "instructions": [{"name": ix_name, "accounts": ["vault", "signer", "token_program"], "args": ["amount"]}],
            }},
            "upgrade_diffs": [{"code_changed": True, "interface_diff": {"added_instructions": [ix_name]}}] if idx % 3 == 1 else [],
            "verified_source": {"status": "unverified"},
        }},
        "traces": {sig: {
            **base_trace(
                sig, slot,
                instructions=[
                    {"path": "0", "parent": None, "program": prog, "decoded": {"instruction": ix_name}, "rpc_parsed": None},
                    {"path": "0.0", "parent": "0", "program": TOKEN_CLASSIC, "decoded": None,
                     "rpc_parsed": {"type": "transferChecked", "info": {"source": vault, "destination": attacker, "mint": mint_usdc, "tokenAmount": {"amount": str(drained)}}}},
                ],
                programs={prog: {"trace_interface": "published", "deployment": {"slot": slot - 12}}},
                token_deltas=[
                    {"index": 1, "address": vault, "owner_before": prog, "owner_after": prog, "mint": mint_usdc,
                     "before_atomic": str(drained + 10_000_000), "after_atomic": "10000000", "delta_atomic": str(-drained)},
                    {"index": 2, "address": attacker, "owner_before": attacker, "owner_after": attacker, "mint": mint_usdc,
                     "before_atomic": "0", "after_atomic": str(drained), "delta_atomic": str(drained)},
                ],
            ),
            "balance_totals": {"opening": open_sol, "closing": close_sol, "fee": 5000},
        }},
        "scorecards": {sig: {
            "transaction_count": 1, "slot_range": [slot, slot],
            "totals": {"jito_mev_tips_sol": "0.05"},
            "flash_loan_protocols_detected": ["Kamino"] if idx % 3 == 0 else [],
            "mint_supply_breakdowns": [{"symbol": "USDC", "supply_event": "transfer_drain", "net_supply_delta_ui": "0", "gross_debits_ui": str(drained / 1e6)}],
            "participants": [
                {"address": attacker, "role": "initiator_or_extractor", "sol_delta": "-0.05"},
                {"address": vault, "role": "drained_pool_or_vault", "sol_delta": "0"},
            ],
            "lean_proofs": [{"claim": "usdc_conservation", "status": "verified", "theorem": "Casebook.signedSumVerifiedIff"}],
        }},
    }
    expected = (
        f"Root-cause mechanism ({mechanics}): in slot {slot}, `{attacker}` invoked `{prog}` instruction `{ix_name}` "
        f"(deployment slot {slot - 12}, upgrade authority `{authority}`) [E1][E2], triggering nested SPL `transferChecked` "
        f"at path `0.0` that drained `{drained}` atomic USDC (`{drained / 1e6:,.2f} USDC`) from vault `{vault}` to `{attacker}` [E2][E3]. "
        f"Lean 4 verified both native lamport conservation (`native_balance`) and the exact zero-sum USDC vault-to-attacker delta (`-{drained} + {drained} = 0`). "
        "Next step: trace onward outflows from the attacker wallet via `auto_trace` and check `bridge_agg` / `attribution` for exchange cashout rails."
    )
    question = (
        f"Explain the exact protocol mechanics behind Solana exploit tx {sig} targeting program {prog}: "
        "inspect the program deployment/IDL, decode the CPI trace path, verify native lamport conservation and the "
        "exact USDC vault balance_delta in Lean 4, run exploit scorecard, and give a clear plain-English walkthrough with next steps."
    )
    actions = [
        {"tool": "program", "key": prog, "offset": 0},
        {"tool": "trace", "key": sig, "offset": 0},
        {"verify": {"kind": "native_balance", "signature": sig}},
        {"verify": {"kind": "balance_delta", "signature": sig, "account": vault, "mint": mint_usdc, "value": -drained}},
        {"tool": "scorecard", "key": sig},
        {"answer": expected, "evidence": ["E1", "E2", "E3"]},
    ]
    return cid, question, {"signature": sig, "program": prog}, expected, fixture, actions


def _build_cex_deposit_sweep_freeze_case(idx, rng):
    """Cross-chain bridge -> fresh deposit address -> CEX hot wallet sweep + Lean 4 verification for LE freeze notice."""
    cid = f"live-cex-freeze-{idx + 1}"
    sol_sig = sim_key(cid + ":sol-bridge", 64)
    eth_attacker = _sim_evm(cid + ":eth-attacker", 20)
    eth_deposit = _sim_evm(cid + ":eth-deposit", 20)
    binance_hot = "0x28c6c06298d514db089934071355e5743bf21d60"
    tx_to_dep = _sim_evm(cid + ":tx-dep", 32)
    tx_sweep = _sim_evm(cid + ":tx-sweep", 32)
    usdc_eth = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
    amt_atomic = rng.randrange(80_000, 950_000) * 10**6
    blk1 = rng.randrange(26_200_000, 27_000_000)
    blk2 = blk1 + rng.randrange(3, 18)
    fixture = {
        "bridge_aggs": {sol_sig: {
            "tx_hash": sol_sig, "matched_count": 1,
            "primary_match": {
                "protocol": "Mayan / Wormhole", "status": "matched",
                "source_chain": "solana", "dest_chain": "ethereum", "dest_address": eth_attacker,
                "from_token": "SOL", "from_amount": "1250", "to_token": "USDC", "to_amount": str(amt_atomic / 1e6),
                "fulfill_tx": tx_to_dep,
            },
            "providers": [],
        }},
        "auto_traces": {eth_attacker: {
            "seed": eth_attacker, "chain": "ethereum", "direction": "out", "node_count": 3, "edge_count": 2,
            "nodes": [
                {"id": eth_attacker, "category": "attacker", "chain": "ethereum", "hop": 0},
                {"id": eth_deposit, "category": "collector", "chain": "ethereum", "hop": 1},
                {"id": binance_hot, "category": "cex", "chain": "ethereum", "hop": 2},
            ],
            "edges": [
                {"source": eth_attacker, "target": eth_deposit, "asset": "USDC", "amount": amt_atomic / 1e6, "signatures": [tx_to_dep]},
                {"source": eth_deposit, "target": binance_hot, "asset": "USDC", "amount": amt_atomic / 1e6, "signatures": [tx_sweep]},
            ],
            "bridge_exits_detected": [], "skipped_noise": [],
        }},
        "multichains": {
            tx_to_dep: {
                "chain": "ethereum", "kind": "tx", "hash": tx_to_dep, "block": blk1, "status": "ok",
                "from": eth_attacker, "to": usdc_eth, "value_wei": "0",
                "token_transfers": [{"from": eth_attacker, "to": eth_deposit, "token": "USDC", "token_address": usdc_eth, "amount_atomic": str(amt_atomic), "amount": amt_atomic / 1e6}],
            },
            tx_sweep: {
                "chain": "ethereum", "kind": "tx", "hash": tx_sweep, "block": blk2, "status": "ok",
                "from": eth_deposit, "to": usdc_eth, "value_wei": "0",
                "token_transfers": [{"from": eth_deposit, "to": binance_hot, "token": "USDC", "token_address": usdc_eth, "amount_atomic": str(amt_atomic), "amount": amt_atomic / 1e6}],
            },
        },
        "attributions": {
            binance_hot: {"address": binance_hot, "chain": "ethereum", "status": "matched",
                          "entity": {"entity": "Binance", "role": "Hot Wallet 14", "kind": "cex"}},
        },
    }
    expected = {
        "dest_wallet": eth_attacker,
        "cex_deposit_address": eth_deposit,
        "cex_hot_wallet": binance_hot,
        "exchange": "Binance",
        "usdc_atomic": amt_atomic,
        "sweep_reconciled": True,
    }
    question = (
        f"Trace Solana bridge exit {sol_sig} all the way to its exchange cashout for a freeze notice: "
        "decode bridge_agg, trace outgoing hops from the Ethereum destination wallet via auto_trace, inspect both raw "
        "Ethereum txs via multichain, confirm the hot wallet via attribution, and prove both the deposit and hot-wallet "
        "USDC balance_delta plus zero-drift conservation in Lean 4. Return dest_wallet, cex_deposit_address, cex_hot_wallet, "
        "exchange, usdc_atomic (integer), and sweep_reconciled (boolean)."
    )
    actions = [
        {"tool": "bridge_agg", "key": sol_sig, "protocol": "auto"},
        {"tool": "auto_trace", "key": eth_attacker, "chain": "ethereum", "direction": "out", "max_hops": 2, "min_amount": 1},
        {"tool": "multichain", "key": tx_to_dep, "chain": "ethereum"},
        {"tool": "multichain", "key": tx_sweep, "chain": "ethereum"},
        {"tool": "attribution", "key": binance_hot},
        {"verify": {"kind": "balance_delta", "signature": tx_to_dep, "account": eth_deposit, "mint": usdc_eth, "value": amt_atomic}},
        {"verify": {"kind": "balance_delta", "signature": tx_sweep, "account": binance_hot, "mint": usdc_eth, "value": amt_atomic}},
        {"verify": {"kind": "signed_sum", "terms": [amt_atomic, -amt_atomic], "value": 0}},
        {"answer": expected, "evidence": ["E1", "E2", "E3", "E4", "E5"]},
    ]
    return cid, question, {"signature": sol_sig}, expected, fixture, actions


def _build_social_incident_intake_case(idx, rng):
    """Start from a tweet URL without addresses: social_post -> protocol_discovery -> program -> history(around_utc)."""
    cid = f"live-incident-intake-{idx + 1}"
    proto_name = ("Lavarage", "VoltFi", "AegisPool", "DriftVault", "SolLendX", "HeliosPool")[idx % 6]
    handle = f"@{proto_name.lower()}xyz"
    tweet_url = f"https://x.com/{proto_name.lower()}xyz/status/{1990000000000000000 + idx}"
    prog = sim_key(cid + ":prog")
    vault = sim_key(cid + ":vault")
    drain_sig = sim_key(cid + ":drain-sig", 64)
    around_utc = "2026-12-14T21:12:00Z"
    slot = rng.randrange(478_000_000, 485_000_000)
    fixture = {
        "social_posts": {tweet_url: {
            "url": tweet_url, "author": proto_name, "handle": handle,
            "text": f"At 21:12 UTC on Dec 14 our SOL lending vault was exploited. Paused while investigating.",
            "leads": {"around_utc_guess": around_utc, "candidate_protocols": [proto_name], "handles": [handle]},
            "caveat": "Off-chain social post lead; verify on-chain.",
        }},
        "protocol_discoveries": {proto_name: {
            "query": proto_name,
            "defillama_matches": [{"name": proto_name, "chains": ["Solana"]}],
            "candidate_solana_addresses": [prog, vault],
            "caveat": "Candidate addresses must be verified on-chain via program/account.",
        }},
        "programs": {prog: {
            "program": prog, "source": f"https://explorer.solana.com/address/{prog}",
            "context_slot": slot + 100, "revision": "observed",
            "deployment": {"loader": UPGRADEABLE_LOADER, "state": "deployed", "slot": slot - 80000, "upgrade_authority": sim_key(cid + ":auth")},
            "interface": {"kind": "anchor_idl", "status": "published", "definition": {"instructions": [{"name": "borrow"}, {"name": "withdraw"}]}},
            "verified_source": {"status": "unverified"},
        }},
        "histories": {vault: {
            "address": vault, "around_utc": around_utc, "window_minutes": 90,
            "events": [{"signature": drain_sig, "slot": slot, "state": "finalized", "source": f"https://explorer.solana.com/tx/{drain_sig}"}],
        }},
    }
    expected = {
        "protocol": proto_name,
        "around_utc": around_utc,
        "verified_program": prog,
        "incident_signature": drain_sig,
        "offchain_post_proves_exploit_alone": False,
    }
    question = (
        f"Investigate incident post {tweet_url} with no on-chain addresses provided: fetch the social post, discover "
        f"candidate protocol addresses for {proto_name}, verify the program on-chain, scan the vault history around "
        "the reported UTC timestamp, and confirm whether the tweet alone proves on-chain loss. Return protocol, "
        "around_utc, verified_program, incident_signature, and offchain_post_proves_exploit_alone (boolean)."
    )
    actions = [
        {"tool": "social_post", "key": tweet_url},
        {"tool": "protocol_discovery", "key": proto_name},
        {"tool": "program", "key": prog, "offset": 0},
        {"tool": "history", "key": vault, "around_utc": around_utc, "window_minutes": 90},
        {"answer": expected, "evidence": ["E1", "E2", "E3", "E4"]},
    ]
    return cid, question, {"social_url": tweet_url}, expected, fixture, actions


def _build_conversational_beginner_trench_case(idx, rng):
    """Plain-English conversational co-investigator response for beginners/degens checking a CA or rugger."""
    cid = f"live-conversational-co-{idx + 1}"
    mint = sim_key(cid + ":mint")
    deployer = sim_key(cid + ":deployer")
    buyer_a = sim_key(cid + ":buyer-a")
    supply = 1_000_000_000 * 10**6
    a_amt = rng.randrange(150, 320) * 10**12
    d_amt = rng.randrange(60, 140) * 10**12
    total_b = a_amt + d_amt
    pct = round((total_b / supply) * 100.0, 2)
    slot = rng.randrange(475_000_000, 485_000_000)
    is_rug = idx % 2 == 0
    fixture = {
        "trench_scans": {mint: {
            "mint": mint, "venue": "Pump.fun", "observed_slot": slot + 25, "bonding_curve": sim_key(cid + ":curve"),
            "token_program": "Token-2022" if is_rug else "SPL Token",
            "safety": {
                "mint_authority": deployer if is_rug else None,
                "freeze_authority": None,
                "risky_token2022_extensions": ["permanentDelegate"] if is_rug else [],
                "top10_non_curve_supply_pct": pct if is_rug else 14.2,
            },
            "launch": {"creation_slot": slot, "deployer": deployer, "jito_tipped_early_txs": 2 if is_rug else 0},
            "bundling": {
                "slot_0_buyer_count": 2 if is_rug else 1,
                "bundled_wallet_count": 2 if is_rug else 0,
                "bundled_tokens_atomic": str(total_b if is_rug else 0),
                "bundled_supply_pct": pct if is_rug else 0.0,
                "shared_funder_rings": [{"funder": sim_key(cid + ":ring"), "funded_wallets": [deployer, buyer_a], "count": 2}] if is_rug else [],
                "deployer_funded_buyers": [buyer_a] if is_rug else [],
                "bundled_wallets": (
                    [
                        {"wallet": deployer, "tokens_atomic": str(d_amt), "slot_offset": 0, "jito_tipped": True, "reasons": ["deployer_self_buy", "slot_0_bundle"]},
                        {"wallet": buyer_a, "tokens_atomic": str(a_amt), "slot_offset": 0, "jito_tipped": True, "reasons": ["slot_0_bundle", "funded_by_deployer"]},
                    ] if is_rug else []
                ),
                "lean_sum_proof": {"status": "verified", "checker": "Lean 4", "theorem": "Casebook.signedSumVerifiedIff"} if is_rug else None,
            },
            "cex_links": {"funding_sources": [], "deployer_cex_funding": [], "freeze_targets": []},
            "verdict": {
                "risk_level": "CRITICAL" if is_rug else "LOW_SIGNAL",
                "risk_score": 92 if is_rug else 12,
                "red_flags": ["Active mint authority", "Token-2022 permanentDelegate", "Slot-0 team bundle"] if is_rug else [],
                "plain_summary": f"High rug risk ({pct}% slot-0 bundle + mint trap)." if is_rug else "No slot-0 team bundle or mint traps detected.",
            },
            "graph": {"nodes": [], "edges": [], "memos": []},
        }},
    }
    if is_rug:
        expected = (
            f"Bottom line: avoid this token (`{mint}`) — it shows **CRITICAL rug & team-bundle signals (92/100)** [E1].\n"
            f"- **How the launch worked**: Deployer `{deployer}` launched on Pump.fun at slot `{slot}` and bundled slot-0 buys with `{buyer_a}` using Jito tips, locking `{pct}%` of supply (`{total_b}` atomic units, verified in Lean 4 via `signedSumVerifiedIff`) [E1].\n"
            f"- **Contract traps**: Mint authority is still active (`{deployer}`) and Token-2022 `permanentDelegate` is enabled — meaning the team can mint infinite supply or drain holders at any time [E1].\n"
            "Want me to trace the deployer's prior launches or follow where their SOL came from (`auto_trace` / `attribution`)?"
        )
        actions = [
            {"tool": "trench_scan", "key": mint},
            {"verify": {"kind": "signed_sum", "terms": [d_amt, a_amt], "value": total_b}},
            {"answer": expected, "evidence": ["E1"]},
        ]
    else:
        expected = (
            f"Bottom line: `{mint}` looks **clean on initial trench checks (LOW_SIGNAL · 12/100)** [E1].\n"
            f"- **Contract safety**: Standard SPL Token, both mint and freeze authorities are revoked, and top-10 non-curve holders hold `14.2%` [E1].\n"
            f"- **Launch behavior**: Launched on Pump.fun at slot `{slot}` by `{deployer}` with `0` detected slot-0 bundle rings or deployer-funded snipers [E1].\n"
            "Note that clean launch checks never guarantee price safety — want me to inspect the deployer's past wallet history (`history`) or top holders next?"
        )
        actions = [
            {"tool": "trench_scan", "key": mint},
            {"answer": expected, "evidence": ["E1"]},
        ]
    question = f"yo check this solana CA {mint} before I ape — is the team bundling or is it a rug? explain simply"
    return cid, question, {"mint": mint}, expected, fixture, actions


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
    _build_multichain_poisoning_case,
    _build_bridge_agg_case,
    _build_pnl_cost_basis_case,
    _build_web_archive_case,
    _build_sql_analytics_case,
    _build_osint_hygiene_case,
    _build_impersonator_case,
    _build_exploit_case_map_case,
    _build_deep_autonomous_investigation_case,
    _build_efficient_tool_routing_case,
    _build_lean_every_turn_solana_case,
    _build_lean_every_turn_evm_split_case,
    _build_lean_bridge_atomic_case,
    _build_epistemic_tool_discipline_case,
    _build_trench_pumpfun_bundle_case,
    _build_protocol_exploit_mechanics_case,
    _build_cex_deposit_sweep_freeze_case,
    _build_social_incident_intake_case,
    _build_conversational_beginner_trench_case,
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
            is_open_ended = isinstance(expected, str)
            result = study(
                question, seed, generate,
                answer_fields=None if is_open_ended else expected,
                reader=reader, verifier=verify_live_claim,
                max_reads=16 if is_open_ended else 8,
                max_proofs=6 if is_open_ended else 4,
                deep=is_open_ended,
            )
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

    metadata_fields = {"chain", "protocol", "method", "phase"}
    live_keys = {
        str(v)
        for case in live_study_benchmark.CASES
        for k, v in case["seed"].items()
        if k not in metadata_fields
    }
    clean_seen = {v for v in seen_keys if v not in ("ethereum", "arbitrum", "base", "solana", "bitcoin", "tron")}
    overlap = clean_seen & live_keys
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
