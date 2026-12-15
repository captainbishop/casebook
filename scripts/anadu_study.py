"""Let a saved Anadu adapter investigate finalized Solana activity with live read tools."""

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile

from attribution import attribute_address, lookup_entity_fast
from bridge_agg import aggregate_bridge
from cctp import pair_bridge
from clustering import analyze_cluster
from evidence import rpc, valid_key
from exploit_scorecard import score_exploit
from graph_engine import auto_trace, expand_node_graph
from impersonator import inspect_view_as
from incident_intake import discover_protocol, fetch_social_post
from launch_cohorts import launch_cohorts
from multichain import inspect_multichain
from native_osint import capture_local_snapshot, inspect_ip_or_domain, resolve_identity
from osint_hub import query_osint
from pnl_engine import compute_pnl
from portfolio import coingecko_token_intel, portfolio
from programs import inspect_program, read_build_registry, reject_nonfinite
from solana_accounts import inspect_account
from solana_trace import trace_transaction
from sql_studio import run_local_sql
from trench_scan import trench_scan_mint
from verification import check_claims, check_with_lean
from wallet import wallet_history, wallet_history_window
from wallet_archive import wallet_archive
from wallet_feed import build_multi_wallet_feed
from web_archive import archive_url


PAGE_SIZE = 8
TRACE_INSTRUCTION_PAGE = 24
READ_LIMIT = 8
PROOF_LIMIT = 3
PROMPT = """You are Anadu, an autonomous Solana & cross-chain forensic investigator. Work from the seed.
Call a read tool before answering. Return one bare JSON object per turn.
Tools:
{"tool":"trace","key":"tx sig","offset":0} | {"tool":"trace","key":"tx sig","path":"ix path"}
{"tool":"program","key":"prog addr","offset":0} | {"tool":"program","key":"prog addr","instruction":"name"}
{"tool":"source","key":"prog addr","path":"dir/ or file","offset":0}
{"tool":"account","key":"addr or mint"} | {"tool":"attribution","key":"addr"}
{"tool":"history","key":"addr","before":"cursor"} | {"tool":"history","key":"Solana addr","around_utc":"YYYY-MM-DDTHH:MM:SSZ","window_minutes":90} | {"tool":"archive","key":"addr","offset":0} | {"tool":"portfolio","key":"addr","offset":0}
{"tool":"bridge","key":"Solana CCTP sig","destination":"optional EVM tx"}
{"tool":"bridge_agg","key":"Solana/EVM tx","protocol":"auto|cctp|relay|mayan|debridge|socket"}
{"tool":"multichain","key":"EVM/BTC/Tron addr or tx","chain":"ethereum|arbitrum|base|bitcoin|tron"}
{"tool":"launch","key":"mint","anchor":"sig","before":"cursor"} | {"tool":"trench_scan","key":"Solana mint CA"} | {"tool":"coingecko_token","key":"Solana mint CA"} | {"tool":"pnl","key":"Solana addr","method":"fifo|lifo|avg"}
{"tool":"auto_trace","key":"Solana/EVM addr","direction":"in|out|both","max_hops":2,"min_amount":1}
{"tool":"cluster","key":"addr1,addr2...","min_confidence":0.45} | {"tool":"scorecard","key":"sig1,sig2..."}
{"tool":"feed","key":"Solana addr","action":"all|swap|bridge|defi|transfer|deploy|memo"} | {"tool":"impersonator","key":"addr"}
{"tool":"social_post","key":"https://x.com/handle/status/..."} | {"tool":"web_snapshot","key":"https://url"} | {"tool":"protocol_discovery","key":"protocol name or @handle"}
{"tool":"web_archive","key":"https://url","timestamp":"YYYYMMDD"} | {"tool":"net_intel","key":"IP or domain"}
{"tool":"identity","key":".sol|.eth|GitHub|Discord ID","kind":"auto|sns|ens|github|discord_id"}
{"tool":"sql","key":"SELECT ..."} | {"tool":"osint","key":"selector","provider":"discord_id"}
Lean 4 verify after reading receipts (exact integer atomic units only; never pass floats):
{"verify":{"kind":"signed_sum","terms":[a,b],"value":c}} | {"verify":{"kind":"native_balance","signature":"Solana sig"}} | {"verify":{"kind":"balance_delta","signature":"Solana sig or 0x tx","account":"addr","mint":"opt token/mint","value":d}} | {"verify":{"kind":"funding_order","source":"sig1 or 0x tx1","target":"sig2 or 0x tx2"}}
Rules: Use {"tool":"program","key":"...","instruction":"name"} directly instead of paging offsets to check whether an instruction exists. If instructions.next_offset is non-null and the target action is absent, call trace with offset=next_offset. Check receipt slot vs program deployment before applying a newer IDL/source. Inspect the underlying raw tx via multichain/trace if auto_trace edges appear rounded rather than inferring missing atomic amounts by subtraction. Separate off-chain OSINT, archived webpages, and address-poisoning dust from cryptographic proof. State gaps explicitly. Cite only successful read IDs (E1, E2...)."""

TOOL_FIELDS = {"program": {"instruction", "offset"}, "history": {"before", "around_utc", "window_minutes"},
               "trace": {"path", "offset"}, "source": {"path", "offset"},
               "account": set(), "archive": {"offset"}, "portfolio": {"offset"},
               "attribution": set(), "bridge": {"destination"}, "launch": {"anchor", "before"}, "trench_scan": set(), "coingecko_token": set(),
               "bridge_agg": {"protocol", "destination"}, "multichain": {"chain"},
               "pnl": {"method"}, "auto_trace": {"direction", "max_hops", "min_amount", "chain"},
               "cluster": {"min_confidence"}, "scorecard": set(),
               "graph": {"direction", "min_amount", "chain"},
               "feed": {"action", "min_sol"}, "impersonator": {"chain"},
               "social_post": set(), "web_snapshot": set(), "protocol_discovery": set(),
               "web_archive": {"timestamp"}, "net_intel": set(), "identity": {"kind"},
               "sql": {"limit"}, "osint": {"provider", "type"}}


def compact(value):
    return json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")


def page(rows, offset, size=PAGE_SIZE):
    return {"total": len(rows), "offset": offset, "next_offset": offset + size if len(rows) > offset + size else None,
            "items": rows[offset:offset + size]}


def source_page(profile, path, offset):
    evidence = profile.get("verified_source", {})
    if evidence.get("status") != "verified":
        raise LookupError("The registry did not match a source commit to the observed deployment.")
    directory = path is None or path.endswith("/")
    target = path.removesuffix("/") if path is not None else ""
    if path is not None and (not re.fullmatch(r"[A-Za-z0-9_.\-/]{1,180}", target)
                             or any(part in ("", ".", "..") for part in target.split("/"))):
        raise ValueError("Use a repository-relative path.")
    repo = urlsplit(evidence["repository"]).path
    commit = evidence["commit"]
    binding = {"program": profile["program"], "commit": commit,
               "deployment_slot": profile["deployment"]["slot"], "executable_sha256": evidence["executable_sha256"]}
    if directory:
        url = f"https://api.github.com/repos{repo}/contents/{target}?ref={commit}"
        limit = 2 * 1024 * 1024
        with urlopen(Request(url, headers={"User-Agent": "Casebook/0.1"}), timeout=8) as response:
            raw = response.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("This directory exceeds the source listing limit. Choose a subdirectory.")
        contents = json.loads(raw, parse_constant=reject_nonfinite)
        if not isinstance(contents, list):
            raise ValueError("Use a directory path ending in / to list its files.")
        entries = []
        prefix = f"{target}/" if target else ""
        for entry in contents:
            name = entry.get("name") if isinstance(entry, dict) else None
            if isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,180}", name) and name not in (".", ".."):
                kind = entry.get("type")
                if kind in ("dir", "file"):
                    suffix = "/" if kind == "dir" else ""
                    entries.append({"path": prefix + name + suffix, "type": kind})
        return {**binding, "source": f"{evidence['pinned_source']}/{target}".rstrip("/"),
                "entries": page(entries, offset), "listing_complete": len(contents) < 1000 and len(entries) == len(contents)}
    url = f"https://raw.githubusercontent.com{repo}/{commit}/{target}"
    with urlopen(Request(url, headers={"User-Agent": "Casebook/0.1"}), timeout=8) as response:
        raw = response.read(256 * 1024 + 1)
    text = raw[:256 * 1024].decode("utf-8", errors="replace")
    end = offset + 3000
    return {**binding, "source": url, "line_start": text.count("\n", 0, offset) + 1, "text": text[offset:end],
            "next_offset": end if end < len(text) else None, "file_truncated": len(raw) > 256 * 1024}


_EVM_ADDR_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
_EVM_HASH_RE = re.compile(r"^0x[0-9a-fA-F]{64}$")


def _is_evm_addr(value):
    return isinstance(value, str) and bool(_EVM_ADDR_RE.match(value.strip()))


def _is_evm_hash(value):
    return isinstance(value, str) and bool(_EVM_HASH_RE.match(value.strip()))


def read_tool(request, profiles, traces):
    tool, key = request.get("tool"), request.get("key")
    if not isinstance(tool, str) or tool not in TOOL_FIELDS or set(request) - {"tool", "key", *TOOL_FIELDS[tool]}:
        raise ValueError("Use one of the documented public read requests.")
    if tool == "trace":
        if not (valid_key(key, 64) or _is_evm_hash(key)):
            raise ValueError("Use a Solana signature or 0x transaction hash for trace reads.")
    elif tool == "bridge":
        if not valid_key(key, 64):
            raise ValueError("Use a signature for trace or bridge reads and an address for other reads.")
    elif tool in ("account", "history", "attribution"):
        if not (valid_key(key, 32) or _is_evm_addr(key)):
            raise ValueError("Use a Solana or 0x EVM address for account, history, or attribution reads.")
    elif tool in ("program", "source", "archive", "portfolio", "launch", "trench_scan", "coingecko_token", "pnl"):
        if not valid_key(key, 32):
            raise ValueError("Use a signature for trace or bridge reads and an address for other reads.")
    elif not isinstance(key, str) or not key.strip():
        raise ValueError("Provide a non-empty key for the requested read tool.")
    offset = request.get("offset", 0)
    if type(offset) is not int or offset < 0:
        raise ValueError("Use a nonnegative integer offset.")
    if tool == "bridge_agg":
        res = aggregate_bridge(key.strip(), protocol=request.get("protocol", "auto"),
                               destination=request.get("destination"))
        return {
            "tx_hash": res["tx_hash"], "matched_count": res["matched_count"],
            "primary_match": res["primary_match"],
            "providers": [{"protocol": p.get("protocol"), "status": p.get("status")} for p in res.get("providers") or []],
        }
    if tool == "multichain":
        res = inspect_multichain(key.strip(), request.get("chain"))
        if isinstance(res, dict) and res.get("kind") == "tx":
            clean_key = key.strip()
            traces[clean_key] = traces[clean_key.lower()] = res
        if res.get("kind") == "address":
            return {
                "chain": res.get("chain"), "kind": "address", "address": res.get("address"),
                "symbol": res.get("symbol"), "balance_native": res.get("balance_native"),
                "nonce": res.get("nonce"), "is_contract": res.get("is_contract"),
                "contract_name": res.get("contract_name"),
                "poisoning_alerts": (res.get("poisoning_alerts") or [])[:6],
                "tokens": (res.get("tokens") or [])[:5],
                "erc20_transfers": [
                    {k: tr.get(k) for k in ("hash", "block", "from", "to", "token", "token_address", "amount", "spoofed_token") if tr.get(k) is not None}
                    for tr in (res.get("erc20_transfers") or [])[:10]
                ],
                "transactions": [
                    {k: tx.get(k) for k in ("hash", "block", "from", "to", "to_name", "method", "value_native", "amount", "token", "status", "poisoning_flag") if tx.get(k) is not None}
                    for tx in (res.get("transactions") or [])[:8]
                ],
                "explorer_note": res.get("explorer_note"),
            }
        return res
    if tool == "pnl":
        rep = compute_pnl(key.strip(), method=request.get("method", "fifo"))
        return {k: rep[k] for k in ("address", "method", "totals", "lean_check", "accounting_policy") if k in rep} | {
            "assets": rep["assets"][:8], "unmatched_sample": rep["unmatched"][:6],
        }
    if tool == "auto_trace":
        res = auto_trace(key.strip(), chain=request.get("chain", "solana"),
                         direction=request.get("direction", "out"),
                         max_hops=int(request.get("max_hops", 2) or 2),
                         min_amount=float(request.get("min_amount", 1.0) or 0))
        return {
            "seed": res["seed"], "chain": res["chain"], "direction": res["direction"],
            "node_count": res["node_count"], "edge_count": res["edge_count"],
            "nodes": [{"id": n["id"], "category": n.get("category"), "chain": n.get("chain"), "hop": n.get("hop")} for n in (res.get("nodes") or [])[:12]],
            "edges": [{"source": e["source"], "target": e["target"], "asset": e.get("asset"), "amount": e.get("amount"),
                       "slot": e.get("slot"), "signatures": (e.get("signatures") or [])[:2], "bridge": e.get("bridge", False)}
                      for e in (res.get("edges") or [])[:12]],
            "bridge_exits_detected": res.get("bridge_exits_detected", [])[:4],
            "skipped_noise": (res.get("skipped_noise") or [])[:6],
        }
    if tool == "cluster":
        res = analyze_cluster(key.strip(), min_confidence=float(request.get("min_confidence", 0.45) or 0.45))
        return {
            "cohort_size": res["cohort_size"], "clusters": res["clusters"],
            "links": res["links"][:12], "methodology_note": res["methodology_note"],
        }
    if tool == "scorecard":
        res = score_exploit(key.strip())
        return {
            "transaction_count": res["transaction_count"], "slot_range": res["slot_range"],
            "totals": res["totals"], "flash_loan_protocols_detected": res["flash_loan_protocols_detected"],
            "mint_supply_breakdowns": res["mint_supply_breakdowns"][:8],
            "participants": res["participants"][:8], "lean_proofs": res["lean_proofs"][:8],
        }
    if tool == "graph":
        return expand_node_graph(key.strip(), chain=request.get("chain", "solana"),
                                 direction=request.get("direction", "both"),
                                 min_amount=float(request.get("min_amount", 0) or 0))
    if tool == "feed":
        if key.strip().startswith("0x"):
            return inspect_multichain(key.strip(), request.get("chain") or "ethereum")
        return build_multi_wallet_feed([key.strip()], action_filter=request.get("action", "all"),
                                       min_sol=float(request.get("min_sol", 0) or 0), limit_per_wallet=12)
    if tool == "net_intel":
        return inspect_ip_or_domain(key.strip())
    if tool == "identity":
        return resolve_identity(key.strip(), kind=request.get("kind", "auto"))
    if tool == "impersonator":
        return inspect_view_as(key.strip(), chain=request.get("chain"), include_positions=False)
    if tool == "social_post":
        return fetch_social_post(key.strip())
    if tool == "web_snapshot":
        return capture_local_snapshot(key.strip())
    if tool == "protocol_discovery":
        return discover_protocol(key.strip())
    if tool == "web_archive":
        return archive_url(key.strip(), timestamp=request.get("timestamp"))
    if tool == "sql":
        return run_local_sql(key.strip(), limit=min(int(request.get("limit", 40) or 40), 100))
    if tool == "osint":
        return query_osint(request.get("provider", "discord_id"), key.strip(),
                           selector_type=request.get("type"))
    if tool in ("program", "source"):
        if key not in profiles:
            profiles[key] = inspect_program(key, source_lookup=read_build_registry)
        profile = profiles[key]
        if tool == "source":
            path = request.get("path")
            if path is not None and not isinstance(path, str):
                raise ValueError("Choose a path within the verified repository.")
            return source_page(profile, path, offset)
        interface = profile["interface"]
        metadata = {field: value for field, value in interface.items() if field != "definition"}
        definitions = interface.get("definition", {}).get("instructions", []) if interface["status"] == "published" else []
        if "instruction" in request:
            for item in definitions:
                if isinstance(item, dict) and item.get("name") == request["instruction"]:
                    return {"program": key, "interface": metadata, "instruction": item}
            raise LookupError("That instruction is absent from the published interface.")
        names = [item["name"] for item in definitions if isinstance(item, dict) and isinstance(item.get("name"), str)]
        previous = next((entry for entry in reversed(profile["history"])
                         if entry["last_observed_slot"] < profile["context_slot"] and entry["deployment"] != profile["deployment"]), None)
        return {"program": key, "source": profile["source"], "revision": profile["revision"],
                "context_slot": profile["context_slot"], "deployment": profile["deployment"], "interface": metadata,
                "previous_deployment_observation": previous, "upgrade_diffs": profile.get("upgrade_diffs", []),
                "verified_source": profile["verified_source"], "instructions": page(names, offset)}
    if tool == "history":
        if key.strip().startswith("0x"):
            return inspect_multichain(key.strip(), request.get("chain") or "ethereum")
        if request.get("around_utc"):
            return wallet_history_window(key.strip(), request["around_utc"],
                                         window_minutes=int(request.get("window_minutes") or 90))
        result = wallet_history(key, request.get("before"))
        return {"address": key, "next": result["next"], "events": [
            {name: row[name] for name in ("signature", "slot", "state", "source")} for row in result["events"]
        ]}
    if tool == "attribution":
        clean_k = key.strip()
        if clean_k.startswith("0x") and len(clean_k) == 42:
            from cases import list_labels
            from multichain import KNOWN_EVM_TOKENS
            private = [lb for lb in list_labels().get("labels", []) if (lb.get("address") or "").lower() == clean_k.lower()]
            known = KNOWN_EVM_TOKENS.get(clean_k.lower())
            entity = lookup_entity_fast(clean_k, include_custom=False)
            return {
                "address": clean_k, "chain": "ethereum",
                "status": "matched" if (entity or known or private) else "unlabeled",
                "entity": entity,
                "known_token_contract": {"symbol": known[0], "name": known[1], "decimals": known[2]} if known else None,
                "private_labels": private,
                "note": "Checked Casebook CEX/protocol/mixer entity registry, canonical EVM tokens, and local private labels.",
            }
        return attribute_address(clean_k)
    if tool == "coingecko_token":
        return coingecko_token_intel(key.strip())
    if tool == "trench_scan":
        res = trench_scan_mint(key.strip())
        return {
            "mint": res["mint"],
            "venue": res["venue"],
            "observed_slot": res["observed_slot"],
            "coingecko_market": res.get("coingecko_market"),
            "bonding_curve": res["bonding_curve"],
            "token_program": res["token_program"],
            "safety": res["safety"],
            "launch": res["launch"],
            "bundling": {
                "slot_0_buyer_count": res["bundling"]["slot_0_buyer_count"],
                "bundled_wallet_count": res["bundling"]["bundled_wallet_count"],
                "bundled_tokens_atomic": res["bundling"]["bundled_tokens_atomic"],
                "bundled_supply_pct": res["bundling"]["bundled_supply_pct"],
                "shared_funder_rings": res["bundling"]["shared_funder_rings"][:6],
                "deployer_funded_buyers": res["bundling"]["deployer_funded_buyers"][:8],
                "bundled_wallets": res["bundling"]["bundled_wallets"][:8],
                "lean_sum_proof": res["bundling"]["lean_sum_proof"],
            },
            "cex_links": res["cex_links"],
            "verdict": res["verdict"],
            "graph": res["graph"],
            "evidence_note": res["evidence_note"],
        }
    if tool == "account":
        if key.strip().startswith("0x"):
            return inspect_multichain(key.strip(), request.get("chain") or "ethereum")
        return inspect_account(key, read=rpc)
    if tool == "bridge":
        return pair_bridge(key, destination=request.get("destination"))
    if tool == "launch":
        view = launch_cohorts(key, request.get("anchor"), before=request.get("before"))
        return {"mint": key, "anchor": view["anchor"], "anchor_kind": view["anchor_kind"],
                "coverage": view["coverage"], "errors": view["errors"],
                "acquisitions": page(view["acquisitions"], 0), "signals": page(view["coordination_signals"], 0)}
    if tool == "archive":
        view = wallet_archive(key, offset=offset)
        coverage = {field: value for field, value in view["coverage"].items() if field != "sources"}
        return {"address": key, "offset": offset, "page_size": view["page_size"], "coverage": coverage,
                "events": view["events"], "counterparties": view["counterparties"]}
    if tool == "portfolio":
        view = portfolio(key, quote_limit=30, positions=False)
        assets = [{field: value for field, value in row.items() if field != "accounts"} for row in view["assets"]]
        return {"address": key, "source": view["source"], "assets": page(assets, offset),
                "valuation_status": view["valuation_status"], "unpriced_assets": view["unpriced_assets"],
                "balance_coverage": view["balance_coverage"], "priced_wallet_assets_usd": view["priced_wallet_assets_usd"]}
    if key.strip().startswith("0x"):
        clean_key = key.strip()
        res = inspect_multichain(clean_key, request.get("chain") or "ethereum")
        if isinstance(res, dict) and res.get("kind") == "tx":
            traces[clean_key] = traces[clean_key.lower()] = res
        return res
    if key not in traces:
        traces[key] = trace_transaction(key)
    trace = traces[key]
    if "path" in request:
        for row in trace["instructions"]:
            if row["path"] == request["path"]:
                profile = trace["programs"].get(row["program"], {})
                return {"signature": key, "slot": trace["slot"], "source": trace["source"], "success": trace["success"],
                        "interface_status": profile.get("trace_interface"), "observed_deployment": profile.get("deployment"),
                        "instruction": row}
        raise LookupError("The receipt does not contain that instruction path.")
    brief = []
    for row in trace["instructions"]:
        item = {"path": row["path"], "program": row["program"]}
        if row["parent"] is not None:
            item["parent"] = row["parent"]
        act = (row["decoded"] or {}).get("instruction") if isinstance(row.get("decoded"), dict) else None
        if act:
            item["action"] = act
        rpc_t = row["rpc_parsed"].get("type") if isinstance(row.get("rpc_parsed"), dict) else (
            "memo" if isinstance(row.get("rpc_parsed"), str) else None
        )
        if rpc_t:
            item["rpc_type"] = rpc_t
        brief.append(item)
    program_interfaces = {
        pid: {
            "trace_interface": prof.get("trace_interface"),
            "deployment_slot": (prof.get("deployment") or {}).get("slot"),
        }
        for pid, prof in trace["programs"].items()
    }
    res = {"signature": key, "slot": trace["slot"], "source": trace["source"], "success": trace["success"],
           "instructions": page(brief, offset, TRACE_INSTRUCTION_PAGE), "program_interfaces": program_interfaces,
           "coverage": trace["coverage"], "balance_check": trace["balance_check"]}
    if offset == 0:
        res["balances"] = {asset: page(rows, 0) for asset, rows in trace["balance_changes"].items()}
    return res


def _parse_int(value):
    if isinstance(value, str) and re.fullmatch(r"-?[0-9]{1,24}", value.strip()):
        value = int(value.strip())
    if type(value) is not int or abs(value) >= 2**80:
        raise ValueError("Use an exact integer in atomic units.")
    return value


def _lookup_trace(traces, signature):
    if not isinstance(signature, str) or not signature.strip():
        return None
    clean = signature.strip()
    return traces.get(clean) or traces.get(clean.lower())


def verify_live_claim(request, traces):
    """Run a Lean 4 check grounded in live trace/multichain receipts already read in this session."""
    if not isinstance(request, dict):
        return {"status": "unresolved", "reason": "Verify request must be a JSON object."}
    kind = request.get("kind")
    try:
        if kind == "signed_sum":
            raw_terms = request.get("terms")
            if not isinstance(raw_terms, list) or not 1 <= len(raw_terms) <= 12:
                raise ValueError("Supply 1 to 12 integer terms for signed_sum.")
            terms = [_parse_int(v) for v in raw_terms]
            value = _parse_int(request.get("value"))
            verdict = check_claims([{"kind": "sum", "terms": terms, "value": value}])[0]
            return {**verdict, "kind": kind, "terms": terms, "value": value}
        if kind == "native_balance":
            signature = request.get("signature")
            trace = _lookup_trace(traces, signature)
            if not isinstance(trace, dict):
                raise ValueError("Read the transaction trace before checking native_balance.")
            if trace.get("kind") == "tx":
                raise ValueError("native_balance checks Solana native lamport conservation; use balance_delta or signed_sum for EVM.")
            totals = trace.get("balance_totals")
            if isinstance(totals, dict) and all(totals.get(k) is not None for k in ("opening", "closing", "fee")):
                verdict = check_with_lean("balance", totals["opening"], totals["closing"], totals["fee"])
                if verdict.get("status") in ("reconciled", "verified"):
                    verdict = {**verdict, "status": "verified"}
                elif verdict.get("status") == "different":
                    verdict = {**verdict, "status": "contradicted"}
                return {**verdict, "kind": "native_balance", "signature": signature, "slot": trace.get("slot")}
            bc = trace.get("balance_check")
            if isinstance(bc, dict) and bc.get("status") in ("reconciled", "verified", "contradicted"):
                status_norm = "verified" if bc["status"] in ("reconciled", "verified") else "contradicted"
                return {
                    "kind": "native_balance", "status": status_norm,
                    "checker": bc.get("checker") or "Lean 4",
                    "theorem": bc.get("theorem") or "Casebook.nativeBalancesReconcileIff",
                    "signature": signature, "slot": trace.get("slot"),
                }
            raise ValueError("The trace lacks a complete native balance set for Lean reconciliation.")
        if kind == "funding_order":
            source, target = request.get("source"), request.get("target")
            src_trace, dst_trace = _lookup_trace(traces, source), _lookup_trace(traces, target)
            if not (isinstance(src_trace, dict) and isinstance(dst_trace, dict)):
                raise ValueError("Read both trace or multichain tx receipts before checking funding_order.")
            if src_trace.get("kind") == "tx" or dst_trace.get("kind") == "tx":
                if src_trace.get("kind") != "tx" or dst_trace.get("kind") != "tx":
                    raise ValueError("Funding order chronology compares two receipts on the same chain.")
                if src_trace.get("chain") != dst_trace.get("chain"):
                    raise ValueError("Funding order compares block ordering on the same chain.")
                if src_trace.get("status") != "ok" or dst_trace.get("status") != "ok":
                    raise ValueError("Funding order requires two successful finalized transactions.")
                src_block, dst_block = src_trace.get("block"), dst_trace.get("block")
                if type(src_block) is not int or type(dst_block) is not int:
                    raise ValueError("Both EVM transactions require integer block numbers.")
                verdict = check_with_lean("funding", src_block, dst_block)
                return {**verdict, "kind": kind, "chain": src_trace.get("chain"),
                        "source_block": src_block, "target_block": dst_block}
            if src_trace.get("success") is not True or dst_trace.get("success") is not True:
                raise ValueError("Funding order requires two successful finalized receipts.")
            verdict = check_with_lean("funding", src_trace["slot"], dst_trace["slot"])
            return {**verdict, "kind": kind, "source_slot": src_trace["slot"], "target_slot": dst_trace["slot"]}
        if kind == "balance_delta":
            signature = request.get("signature")
            trace = _lookup_trace(traces, signature)
            if not isinstance(trace, dict):
                raise ValueError("Read the transaction trace or multichain tx before checking balance_delta.")
            account = str(request.get("account", "")).strip()
            mint = request.get("mint")
            mint_str = str(mint).strip() if mint is not None else ""
            value = _parse_int(request.get("value"))
            if trace.get("kind") == "tx":
                acct_l = account.lower()
                if not acct_l:
                    raise ValueError("Specify the EVM account address for balance_delta.")
                if mint_str and mint_str.lower() not in ("eth", "native"):
                    mint_l = mint_str.lower()
                    signed_terms = []
                    matched_asset = None
                    for row in trace.get("token_transfers") or []:
                        if not isinstance(row, dict):
                            continue
                        t_addr = str(row.get("token_address") or "").lower()
                        t_sym = str(row.get("token") or row.get("symbol") or "").lower()
                        if mint_l not in (t_addr, t_sym):
                            continue
                        raw_val = row.get("amount_atomic") or row.get("value_atomic") or row.get("amount_raw")
                        if raw_val is None:
                            continue
                        amt = _parse_int(raw_val)
                        src_l = str(row.get("from") or "").lower()
                        dst_l = str(row.get("to") or "").lower()
                        if dst_l == acct_l and src_l != acct_l:
                            signed_terms.append(amt)
                            matched_asset = row.get("token_address") or row.get("token") or matched_asset
                        elif src_l == acct_l and dst_l != acct_l:
                            signed_terms.append(-amt)
                            matched_asset = row.get("token_address") or row.get("token") or matched_asset
                    if not signed_terms:
                        raise ValueError("The cited EVM address and token do not identify a transfer delta in this tx.")
                    verdict = check_claims([{"kind": "sum", "terms": signed_terms, "value": value}])[0]
                    return {**verdict, "kind": kind, "chain": trace.get("chain"), "signature": signature,
                            "account": account, "mint": matched_asset or mint_str}
                wei = _parse_int(trace.get("value_wei") or "0")
                src_l = str(trace.get("from") or "").lower()
                dst_l = str(trace.get("to") or "").lower()
                if acct_l == dst_l and acct_l != src_l:
                    signed_wei = wei
                elif acct_l == src_l and acct_l != dst_l:
                    signed_wei = -wei
                elif acct_l in (src_l, dst_l):
                    signed_wei = 0
                else:
                    raise ValueError("The cited EVM address does not match sender or recipient in this tx.")
                verdict = check_claims([{"kind": "sum", "terms": [signed_wei], "value": value}])[0]
                return {**verdict, "kind": kind, "chain": trace.get("chain"), "signature": signature,
                        "account": account, "mint": trace.get("chain") or "ETH"}
            before = after = None
            is_native_mint = not mint_str or mint_str.upper() == "SOL" or mint_str.lower() == "native"
            if not is_native_mint:
                matches = [row for row in trace.get("balance_changes", {}).get("tokens", [])
                           if row.get("mint") == mint_str and account in (
                               str(row.get("index")), row.get("address"), row.get("owner_before"), row.get("owner_after")
                           )]
                if len(matches) != 1 or matches[0].get("before_atomic") is None or matches[0].get("after_atomic") is None:
                    raise ValueError("The cited token account and mint do not identify a unique balance delta.")
                before, after = _parse_int(matches[0]["before_atomic"]), _parse_int(matches[0]["after_atomic"])
            else:
                matches = [row for row in trace.get("balance_changes", {}).get("native", [])
                           if account in (str(row.get("index")), row.get("address"))]
                if len(matches) != 1:
                    raise ValueError("The cited native account does not identify a unique balance delta.")
                before, after = _parse_int(matches[0]["before_lamports"]), _parse_int(matches[0]["after_lamports"])
            verdict = check_claims([{"kind": "sum", "terms": [after, -before], "value": value}])[0]
            return {**verdict, "kind": kind, "signature": signature, "account": account, "mint": mint_str or None}
        raise ValueError("Choose signed_sum, native_balance, balance_delta, or funding_order.")
    except ValueError as error:
        return {"status": "unresolved", "reason": str(error)}


def _normalize_decision(obj):
    if not isinstance(obj, dict):
        return None
    if "tool" in obj or set(obj) == {"verify"} or "answer" in obj:
        return obj
    # Normalize shorthand tool calls emitted by LLMs like {"trace": "0x..."} or {"multichain": "0x...", "chain": "ethereum"}
    matched_tools = [k for k in obj if k in TOOL_FIELDS]
    if len(matched_tools) == 1:
        tname = matched_tools[0]
        val = obj[tname]
        if isinstance(val, str) and val.strip():
            norm = {"tool": tname, "key": val.strip()}
            for extra_k, extra_v in obj.items():
                if extra_k != tname and extra_k in TOOL_FIELDS[tname]:
                    norm[extra_k] = extra_v
            return norm
        if isinstance(val, dict) and isinstance(val.get("key"), str) and val["key"].strip():
            norm = {"tool": tname, "key": val["key"].strip()}
            for extra_k, extra_v in val.items():
                if extra_k != "key" and extra_k in TOOL_FIELDS[tname]:
                    norm[extra_k] = extra_v
            return norm
    return None


def _looks_like_raw_json(text):
    stripped = (text or "").strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if len(lines) >= 2:
            stripped = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:]).strip()
    if not stripped.startswith("{"):
        return False
    if stripped.endswith("}"):
        try:
            parsed = json.loads(stripped, parse_constant=reject_nonfinite)
            if isinstance(parsed, dict) and "answer" not in parsed:
                return True
        except (ValueError, RecursionError):
            pass
    lowered = stripped.lower()
    return any(lowered.startswith(prefix) for prefix in ('{"tool"', '{ "tool"', '{"verify"', '{ "verify"', '{"trace"', '{"multichain"'))


def _summarize_observations_fallback(observations):
    """Build a concise plain-English summary from live tool observations if the model fails to emit prose."""
    lines = []
    for obs in observations:
        eid = obs.get("evidence")
        req = obs.get("request") or {}
        res = obs.get("result")
        if not eid or not isinstance(res, dict):
            continue
        tool = req.get("tool")
        key = req.get("key", "")
        if tool == "identity":
            target = res.get("ethereum_address") or res.get("solana_owner") or res.get("status")
            lines.append(f"Resolved {key} -> {target} [{eid}].")
        elif tool == "multichain":
            if res.get("kind") == "address":
                bal = res.get("balance_native")
                sym = res.get("symbol") or res.get("chain", "")
                alerts = res.get("poisoning_alerts") or []
                lines.append(
                    f"Inspected {res.get('chain', 'EVM')} address {res.get('address', key)}: "
                    f"balance {bal} {sym}, nonce {res.get('nonce')}, "
                    f"{len(res.get('transactions') or [])} recent txs, {len(alerts)} poisoning alert(s) [{eid}]."
                )
            else:
                lines.append(f"Decoded {res.get('chain', 'EVM')} tx {key[:14]}… [{eid}].")
        elif tool == "auto_trace":
            lines.append(
                f"Traced {res.get('chain', 'on-chain')} flows from {key[:14]}…: "
                f"{res.get('node_count', 0)} nodes, {res.get('edge_count', 0)} edges [{eid}]."
            )
        elif tool == "attribution":
            ent = (res.get("entity") or {}).get("entity") or (res.get("known_label") or {}).get("entity")
            lines.append(f"Attribution check on {key[:14]}…: {ent or res.get('status', 'checked')} [{eid}].")
        elif tool == "coingecko_token":
            sym = res.get("symbol") or key[:10]
            px = res.get("price_usd")
            liq = res.get("total_reserve_usd")
            fdv = res.get("fdv_usd")
            px_s = f"${px:.6g}" if px is not None else "n/a"
            liq_s = f"${liq:,.0f}" if liq is not None else "n/a"
            fdv_s = f"${fdv:,.0f}" if fdv is not None else "n/a"
            lines.append(
                f"CoinGecko Onchain intel for {sym} ({key[:12]}…): price {px_s}, pool liquidity {liq_s}, FDV {fdv_s} [{eid}]."
            )
        elif tool == "trench_scan":
            verdict = res.get("verdict") or {}
            bund = res.get("bundling") or {}
            lines.append(
                f"Trench scan on {key[:14]}… ({res.get('venue', 'Solana')}): {verdict.get('risk_level', 'CHECKED')} "
                f"({verdict.get('risk_score', 0)}/100) — {bund.get('bundled_wallet_count', 0)} bundled wallet(s) "
                f"holding {bund.get('bundled_supply_pct', 0)}% supply [{eid}]."
            )
        else:
            lines.append(f"Completed {tool} check on {str(key)[:20]} [{eid}].")
    return "\n".join(lines) if lines else "Collected live on-chain observations; click Write Full Report for the structured breakdown."


def parse_decision(raw):
    text = raw.rsplit("</think>", 1)[-1].strip()
    lines = text.splitlines()
    fence = chr(96) * 3
    if len(lines) >= 3 and lines[0].lower().strip() in (fence, fence + "json") and lines[-1].strip() == fence:
        text = "\n".join(lines[1:-1]).strip()
    try:
        parsed = json.loads(text, parse_constant=reject_nonfinite)
        norm = _normalize_decision(parsed)
        return norm if norm is not None else parsed
    except (ValueError, RecursionError):
        pass
    # Also extract an embedded tool/verify JSON object when conversational models emit a brief lead-in sentence before JSON
    decoder = json.JSONDecoder(parse_constant=reject_nonfinite)
    idx = 0
    while True:
        pos = text.find("{", idx)
        if pos == -1:
            return None
        try:
            obj, end = decoder.raw_decode(text, pos)
            norm = _normalize_decision(obj)
            if norm is not None:
                return norm
            idx = end
        except (ValueError, RecursionError):
            idx = pos + 1


class ContextLimitError(ValueError):
    """The model reached its configured conversation window."""


def _compact_history_for_final(messages, available_ids):
    """Trim verbose earlier tool payloads when nearing the context window so Anadu can still write its grounded brief."""
    compacted = [messages[0], messages[1]]
    for msg in messages[2:]:
        content = msg["content"]
        if msg["role"] == "user" and content.startswith("Read result: ") and len(content) > 900:
            content = content[:900] + '…"}'
        compacted.append({"role": msg["role"], "content": content})
    compacted.append({
        "role": "user",
        "content": (
            f"Context budget nearly full. Synthesize your final evidence-cited answer now using only the reads collected "
            f"({sorted(available_ids)}). Return one bare JSON object: "
            + compact({"answer": "your sourced forensic brief", "evidence": sorted(available_ids)})
        ),
    })
    return compacted


CONVERSATIONAL_PROMPT = """You are Anadu, an autonomous on-chain investigator inside Casebook.
Talk like a sharp human investigator colleague — natural, direct, and calibrated to what the user actually said. Understand everyday language and crypto/Solana slang (rug, drainer, freshies, cabal, snipe, bundle, wash trading, exit liquidity, CT, aping, etc.).

Conversational restraint (CRITICAL):
- Match the user's brevity and intent. If someone just says "hi", "hey", "gm", "yo", "sup", "how are you", or "thanks", reply naturally in ONE short casual sentence (e.g., "Hey — what are we looking at?" or "Gm! Got a wallet or tx on your radar?").
- NEVER recite a menu of your features, supported inputs, or tools unless the user explicitly asks what you can do.

You have live read-only on-chain & web tools you can call whenever real blockchain or web verification is needed. To call a tool, return ONLY one bare JSON object:
Multi-chain & EVM (0x / Bitcoin / Tron / Cross-Chain):
{"tool":"multichain","key":"0x/BTC/Tron addr or tx","chain":"ethereum|arbitrum|base|bitcoin|tron"}
{"tool":"auto_trace","key":"Solana or 0x addr","chain":"solana|ethereum|arbitrum|base","direction":"in|out|both","max_hops":2,"min_amount":0.01}
{"tool":"bridge_agg","key":"Solana/EVM tx","protocol":"auto|cctp|relay|mayan|debridge|socket"}
{"tool":"identity","key":".sol|.eth|GitHub|Discord ID","kind":"auto|sns|ens|github|discord_id"}
{"tool":"social_post","key":"https://x.com/handle/status/..."} | {"tool":"web_snapshot","key":"https://url"} | {"tool":"protocol_discovery","key":"protocol name or @handle"}
{"tool":"web_archive","key":"https://url","timestamp":"YYYYMMDD"} | {"tool":"net_intel","key":"IP or domain"}
{"tool":"sql","key":"SELECT ..."} | {"tool":"osint","key":"selector","provider":"discord_id"}
Solana-specific (base58 addresses, programs & signatures ONLY — do NOT pass 0x EVM hashes to these):
{"tool":"trace","key":"Solana tx sig","offset":0} | {"tool":"trace","key":"Solana tx sig","path":"ix path"}
{"tool":"program","key":"Solana prog addr","offset":0} | {"tool":"program","key":"Solana prog addr","instruction":"name"}
{"tool":"source","key":"Solana prog addr","path":"dir/ or file","offset":0}
{"tool":"account","key":"Solana addr or mint"} | {"tool":"attribution","key":"Solana or 0x addr"}
{"tool":"history","key":"Solana or 0x addr","before":"cursor"} | {"tool":"history","key":"Solana addr","around_utc":"YYYY-MM-DDTHH:MM:SSZ","window_minutes":90} | {"tool":"archive","key":"Solana addr","offset":0} | {"tool":"portfolio","key":"Solana addr","offset":0}
{"tool":"bridge","key":"Solana CCTP sig","destination":"optional EVM tx"}
{"tool":"launch","key":"Solana mint","anchor":"sig","before":"cursor"} | {"tool":"trench_scan","key":"Solana mint CA"} | {"tool":"coingecko_token","key":"Solana mint CA"} | {"tool":"pnl","key":"Solana addr","method":"fifo|lifo|avg"}
{"tool":"cluster","key":"Solana addr1,addr2...","min_confidence":0.45} | {"tool":"scorecard","key":"Solana sig1,sig2..."}
{"tool":"feed","key":"Solana addr","action":"all|swap|bridge|defi|transfer|deploy|memo"} | {"tool":"impersonator","key":"Solana addr"}
Lean 4 verification after reading receipts (exact integer atomic units only; never pass floats):
{"verify":{"kind":"signed_sum","terms":[a,b],"value":c}} | {"verify":{"kind":"native_balance","signature":"Solana sig"}} | {"verify":{"kind":"balance_delta","signature":"Solana sig or 0x tx","account":"addr","mint":"opt token/mint","value":d}} | {"verify":{"kind":"funding_order","source":"sig1 or 0x tx1","target":"sig2 or 0x tx2"}}

Rules:
- For greetings, casual chat, conceptual questions, or follow-up clarifications, reply directly in natural plain text (do NOT wrap conversational replies in JSON).
- When calling a tool or Lean 4 check, output ONLY the bare JSON object with NO preface or prose before/after it.
- First-principles protocol & exploit intelligence: Do NOT just list raw hashes. Read the actual transaction path, CPI/contract calls, mint/authority state, and fund flows so you understand and clearly explain *how* the event happened — whether it is a Pump.fun/PumpSwap slot-0 team-wallet bundle or serial rug (use trench_scan + cluster + attribution), a DeFi flash-loan/oracle/vault exploit (use program + trace + scorecard), a malicious upgrade, a zero-ETH EVM approval/permit drain (use multichain + spoof filtering), a cross-chain bridge exit (use bridge_agg), or a CEX deposit sweep (use auto_trace + attribution). Compose tools freely based on what the live evidence reveals.
- Conversational co-investigator style: Explain findings clearly so both a newcomer and a seasoned analyst can follow — lead with the plain-English bottom line, walk through the confirmed tx mechanics and Lean 4 verified totals citing [E1], [E2]…, flag any CEX/freeze leads, and end with 1-2 focused follow-up options the user might want to dig into next.
- Tool efficiency: NEVER re-call identity if [Detected context] already provides the resolved evm_address or address. Use {"tool":"program","key":"...","instruction":"name"} directly instead of paging offsets to check an instruction.
- Per-turn Lean 4 checks: Cite lean_checks returned in Tool result; inspect the raw tx via multichain/trace if auto_trace edges look rounded rather than inferring missing atomic units by subtraction. Never pass floats to verify or call balance_delta before reading the receipt.
- When asked about a specific wallet, .sol/.eth name, token CA, tx, program, bridge, domain, tweet URL, or incident screenshot without on-chain addresses: call social_post (if a tweet URL) and/or protocol_discovery (using the protocol name/handle) first to find candidate program/vault IDs, verify them on-chain with program/account/trench_scan, scan incident UTC timestamps via history(around_utc=...), trace drains, and verify accounting with Lean 4 — never fabricate balances, hashes, or attributions.
- Always separate confirmed cryptographic on-chain proof (and Lean 4 theorems) from behavioral clustering leads, off-chain OSINT, and address-poisoning spam."""


def verify_turn_evidence(decision, result, traces, observations, verify_fn, emit, step_idx):
    """Run grounded Lean 4 verification right after each evidentiary tool turn inside converse()."""
    if not (isinstance(decision, dict) and isinstance(result, dict)):
        return []
    tool = decision.get("tool")
    key = str(decision.get("key") or "").strip()
    existing_sigs = {
        json.dumps(obs["proof"], sort_keys=True, separators=(",", ":"))
        for obs in observations if isinstance(obs, dict) and isinstance(obs.get("proof"), dict)
    }
    added = []

    def _record(verdict):
        if not isinstance(verdict, dict) or verdict.get("status") not in ("verified", "contradicted"):
            return
        sig = json.dumps(verdict, sort_keys=True, separators=(",", ":"))
        if sig in existing_sigs:
            return
        existing_sigs.add(sig)
        observations.append({"proof": verdict, "auto_verified": True, "turn": step_idx})
        added.append(verdict)
        emit({"type": "proof", "step": step_idx, "proof": verdict})

    def _safe_int(raw):
        try:
            return _parse_int(raw) if raw is not None else None
        except ValueError:
            return None

    # 1. Solana transaction trace: native conservation, per-mint SPL signed_sum, and slot chronology
    if tool == "trace" and key and not key.startswith("0x") and "instruction" not in result:
        if isinstance(result.get("balance_check"), dict) or isinstance(result.get("balance_totals"), dict):
            _record(verify_fn({"kind": "native_balance", "signature": key}, traces))
        tok_items = ((result.get("balances") or {}).get("tokens") or {}).get("items") or []
        by_mint = {}
        for row in tok_items:
            if not isinstance(row, dict) or not row.get("mint"):
                continue
            delta = _safe_int(row.get("delta_atomic"))
            if delta is not None and delta != 0:
                by_mint.setdefault(row["mint"], []).append(delta)
        for mint, deltas in by_mint.items():
            if 2 <= len(deltas) <= 12:
                verdict = verify_fn({"kind": "signed_sum", "terms": deltas, "value": sum(deltas)}, traces)
                if isinstance(verdict, dict):
                    verdict = {**verdict, "mint": mint, "signature": key}
                _record(verdict)
        sol_ordered = []
        seen_sol = set()
        for k, tr in traces.items():
            if (not str(k).startswith("0x")) and isinstance(tr, dict) and tr.get("success") is True and isinstance(tr.get("slot"), int):
                sig_id = str(tr.get("signature") or k)
                if sig_id not in seen_sol:
                    seen_sol.add(sig_id)
                    sol_ordered.append((tr["slot"], sig_id))
        if len(sol_ordered) >= 2:
            sol_ordered.sort(key=lambda item: item[0])
            if sol_ordered[0][0] != sol_ordered[-1][0] and key in (sol_ordered[0][1], sol_ordered[-1][1]):
                _record(verify_fn({"kind": "funding_order", "source": sol_ordered[0][1], "target": sol_ordered[-1][1]}, traces))

    # 2. EVM multichain/trace transaction: exact atomic token_transfers signed_sum + block chronology
    elif tool in ("multichain", "trace") and result.get("kind") == "tx" and key:
        tts = result.get("token_transfers") or []
        by_asset = {}
        for row in tts:
            if not isinstance(row, dict):
                continue
            asset = str(row.get("token") or row.get("symbol") or row.get("token_address") or "TOKEN")
            amt = _safe_int(row.get("amount_atomic") or row.get("value_atomic") or row.get("amount_raw"))
            if amt is not None and amt > 0:
                by_asset.setdefault(asset, []).append(amt)
        for asset, legs in by_asset.items():
            if len(legs) == 1:
                verdict = verify_fn({"kind": "signed_sum", "terms": [legs[0], -legs[0]], "value": 0}, traces)
                if isinstance(verdict, dict):
                    verdict = {**verdict, "asset": asset, "atomic_amount": legs[0], "tx": key}
                _record(verdict)
            elif 2 <= len(legs) <= 12:
                verdict = verify_fn({"kind": "signed_sum", "terms": legs, "value": sum(legs)}, traces)
                if isinstance(verdict, dict):
                    verdict = {**verdict, "asset": asset, "tx": key}
                _record(verdict)
        evm_ordered = []
        seen_evm = set()
        for k, tr in traces.items():
            if isinstance(tr, dict) and tr.get("kind") == "tx" and tr.get("status") == "ok" and isinstance(tr.get("block"), int):
                tx_id = str(tr.get("hash") or k).lower()
                if tx_id not in seen_evm:
                    seen_evm.add(tx_id)
                    evm_ordered.append((tr["block"], tx_id, tr.get("chain")))
        if len(evm_ordered) >= 2:
            evm_ordered.sort(key=lambda item: item[0])
            if evm_ordered[0][0] != evm_ordered[-1][0] and evm_ordered[0][2] == evm_ordered[-1][2]:
                _record(verify_fn({"kind": "funding_order", "source": evm_ordered[0][1], "target": evm_ordered[-1][1]}, traces))

    # 3. auto_trace outgoing edge sums (explicitly annotated when edges use rounded display amounts)
    elif tool == "auto_trace":
        seed_addr = str(result.get("seed") or key).lower()
        by_asset = {}
        for edge in result.get("edges") or []:
            if not isinstance(edge, dict):
                continue
            if str(edge.get("source") or "").lower() != seed_addr:
                continue
            amt = edge.get("amount")
            asset = str(edge.get("asset") or "").strip()
            if isinstance(amt, (int, float)) and not isinstance(amt, bool) and amt > 0 and asset:
                scale = 10**8 if asset.upper() in ("WBTC", "BTC") else 10**6
                scaled = int(round(float(amt) * scale))
                if scaled > 0:
                    by_asset.setdefault(asset, []).append(scaled)
        for asset, legs in by_asset.items():
            if 2 <= len(legs) <= 12:
                verdict = verify_fn({"kind": "signed_sum", "terms": legs, "value": sum(legs)}, traces)
                if isinstance(verdict, dict):
                    verdict = {
                        **verdict, "asset": asset, "seed": key,
                        "precision_note": "display_amounts_may_be_rounded_verify_raw_tx_for_exact_atomic",
                    }
                _record(verdict)

    # 4. pnl / scorecard: promote computed Lean 4 checks directly on that turn
    elif tool == "pnl" and isinstance(result.get("lean_check"), dict):
        lc = result["lean_check"]
        if lc.get("status") in ("reconciled", "verified", "contradicted"):
            _record({
                "kind": "signed_sum",
                "status": "verified" if lc["status"] in ("reconciled", "verified") else "contradicted",
                "checker": lc.get("checker") or "Lean 4",
                "theorem": lc.get("theorem") or "Casebook.signedSumVerifiedIff",
                "address": result.get("address") or key,
            })
    elif tool == "scorecard" and isinstance(result.get("lean_proofs"), list):
        for lp in result["lean_proofs"][:2]:
            if isinstance(lp, dict) and lp.get("status") in ("reconciled", "verified", "contradicted"):
                _record({
                    **lp,
                    "kind": lp.get("kind") or "signed_sum",
                    "status": "verified" if lp["status"] in ("reconciled", "verified") else "contradicted",
                    "checker": lp.get("checker") or "Lean 4",
                })
    elif tool == "trench_scan" and isinstance((result.get("bundling") or {}).get("lean_sum_proof"), dict):
        lp = result["bundling"]["lean_sum_proof"]
        if lp.get("status") in ("reconciled", "verified", "contradicted"):
            _record({
                **lp,
                "kind": "signed_sum",
                "status": "verified" if lp["status"] in ("reconciled", "verified") else "contradicted",
                "checker": lp.get("checker") or "Lean 4",
                "mint": result.get("mint") or key,
            })
    return added


def converse(question, generate, *, seed=None, history=None, reader=None, verifier=None,
             max_reads=16, max_proofs=4, deep=False, on_event=None):
    """Unified natural conversation + autonomous live tool-calling loop powered directly by the model."""
    emit = on_event or (lambda _ev: None)
    # Keep system prompt byte-identical across turns so inference engine KV-cache prefix stays hot
    messages = [{"role": "system", "content": CONVERSATIONAL_PROMPT}]
    for turn in (history or [])[-8:]:
        role = turn.get("role")
        text = str(turn.get("text") or "").strip()
        if role in ("user", "assistant") and text:
            messages.append({"role": role, "content": text[:1600]})

    user_msg = question
    if seed:
        deep_tag = " [Deep autonomous trace active: follow funding, CPI/token hops, bridges, poisoning checks, and Lean 4 proofs.]" if deep else ""
        user_msg = f"{question}\n[Detected context: {compact(seed)}]{deep_tag}"
    messages.append({"role": "user", "content": user_msg})

    profiles, traces, observations = {}, {}, []
    thoughts = []
    cached = {}
    proof_count = 0
    read_fn = reader or read_tool
    verify_fn = verifier or verify_live_claim

    for step_idx in range(1, max_reads + max_proofs + 4):
        emit({"type": "thinking", "step": step_idx, "message": "Thinking…" if step_idx == 1 else "Analyzing new evidence…"})
        step_thought_chunks = []

        def _on_chunk(kind, delta):
            if kind == "thought":
                step_thought_chunks.append(delta)
                emit({"type": "thought", "step": step_idx, "delta": delta})
            elif kind == "answer_delta":
                emit({"type": "answer_delta", "step": step_idx, "delta": delta})
            elif kind == "status":
                emit({"type": "thinking", "step": step_idx, "message": delta})

        try:
            try:
                raw = generate(messages, _on_chunk)
            except TypeError:
                raw = generate(messages)
        except ContextLimitError:
            if cached:
                emit({"type": "thinking", "step": step_idx, "message": "Synthesizing findings from collected evidence…"})
                try:
                    raw = generate(_compact_history_for_final(messages, cached.values()))
                except ContextLimitError:
                    return {"status": "context_limit", "answer": None, "evidence": sorted(cached.values()),
                            "observations": observations, "thoughts": thoughts}
            else:
                return {"status": "context_limit", "answer": None, "evidence": [],
                        "observations": observations, "thoughts": thoughts}

        if not step_thought_chunks and "</think>" in raw:
            inline_thought = raw.split("</think>", 1)[0].replace("<think>", "").strip()
            if inline_thought:
                step_thought_chunks.append(inline_thought)
                emit({"type": "thought", "step": step_idx, "delta": inline_thought})
        step_thought_text = "".join(step_thought_chunks).strip()
        if step_thought_text:
            thoughts.append({"step": step_idx, "text": step_thought_text})

        cleaned_raw = raw.rsplit("</think>", 1)[-1].strip()
        decision = parse_decision(cleaned_raw)

        # 1. Model chose to call a live tool
        if isinstance(decision, dict) and "tool" in decision and "answer" not in decision:
            key = compact(decision)
            if key in cached:
                feedback = {"evidence": cached[key], "cached": True}
            elif sum("request" in row for row in observations) >= max_reads:
                feedback = {"error": "Read budget reached. Summarize your findings naturally citing collected evidence."}
            else:
                emit({"type": "tool_start", "step": step_idx, "tool": decision.get("tool"),
                      "key": str(decision.get("key") or ""),
                      "message": f"Running {decision.get('tool')} on {str(decision.get('key') or '')[:20]}…"})
                try:
                    result = read_fn(decision, profiles, traces)
                except (LookupError, OSError, RuntimeError, ValueError, sqlite3.Error) as error:
                    observations.append({"request": decision, "error": str(error)})
                    emit({"type": "tool_error", "step": step_idx, "tool": decision.get("tool"), "error": str(error)})
                    feedback = {"error": str(error)}
                else:
                    evidence = f"E{sum('evidence' in row for row in observations) + 1}"
                    cached[key] = evidence
                    observations.append({"evidence": evidence, "request": decision, "result": result})
                    emit({"type": "tool_done", "step": step_idx, "evidence": evidence,
                          "request": decision, "observations": list(observations)})
                    turn_proofs = verify_turn_evidence(decision, result, traces, observations, verify_fn, emit, step_idx)
                    feedback = {"evidence": evidence, "result": result}
                    if turn_proofs:
                        feedback["lean_checks"] = turn_proofs
            messages.extend([
                {"role": "assistant", "content": compact(decision)},
                {"role": "user", "content": "Tool result: " + compact(feedback)},
            ])
            continue

        # 2. Model chose to run a Lean 4 formal proof check
        if isinstance(decision, dict) and set(decision) == {"verify"}:
            if proof_count >= max_proofs:
                feedback = {"error": "Lean verification budget reached. Deliver your grounded answer now."}
            else:
                proof_count += 1
                emit({"type": "tool_start", "step": step_idx, "tool": "lean4", "key": decision["verify"].get("kind", "check"),
                      "message": f"Verifying {decision['verify'].get('kind', 'claim')} in Lean 4…"})
                verdict = verify_fn(decision["verify"], traces)
                observations.append({"verify": decision["verify"], "proof": verdict})
                emit({"type": "proof", "step": step_idx, "proof": verdict})
                feedback = {"proof": verdict}
            messages.extend([
                {"role": "assistant", "content": compact(decision)},
                {"role": "user", "content": "Proof result: " + compact(feedback)},
            ])
            continue

        # 3. Model returned structured {"answer": ..., "evidence": [...]}
        if isinstance(decision, dict) and "answer" in decision:
            ans = decision["answer"]
            ans_text = ans if isinstance(ans, str) else json.dumps(ans, indent=2)
            refs = [r for r in (decision.get("evidence") or []) if isinstance(r, str) and r in cached.values()] or sorted(cached.values())
            return {"status": "answered", "answer": ans_text, "evidence": refs,
                    "observations": observations, "thoughts": thoughts}

        # 4. Model replied naturally in plain language — guard against truncated/malformed/shorthand tool JSON!
        if cleaned_raw:
            if _looks_like_raw_json(cleaned_raw):
                messages.append({"role": "user", "content": (
                    f"Do not output raw JSON. Write your complete, clear forensic brief in plain English now "
                    f"using the evidence already collected ({sorted(cached.values())})."
                )})
                continue
            return {"status": "answered", "answer": cleaned_raw, "evidence": sorted(cached.values()),
                    "observations": observations, "thoughts": thoughts}

    # Final synthesis pass if read budget expired after collecting live evidence
    if cached:
        emit({"type": "thinking", "step": max_reads + 1, "message": "Writing final forensic brief from collected evidence…"})
        synth_msgs = messages + [{"role": "user", "content": (
            f"All tool reads are complete ({sorted(cached.values())}). Write a concise, thorough forensic brief "
            "in clear plain English summarizing every confirmed transfer, address, amount, spoof/poisoning trap filtered, "
            "and next investigative leads. Cite [E1], [E2], etc. Do NOT output JSON."
        )}]
        try:
            final_raw = generate(synth_msgs)
            final_clean = final_raw.rsplit("</think>", 1)[-1].strip()
            if final_clean and not _looks_like_raw_json(final_clean):
                return {"status": "answered", "answer": final_clean, "evidence": sorted(cached.values()),
                        "observations": observations, "thoughts": thoughts}
        except Exception:
            pass
        return {"status": "answered", "answer": _summarize_observations_fallback(observations),
                "evidence": sorted(cached.values()), "observations": observations, "thoughts": thoughts}

    return {"status": "read_limit", "answer": None, "evidence": sorted(cached.values()),
            "observations": observations, "thoughts": thoughts}


def study(question, seed, generate, *, answer_fields=None, reader=None, verifier=None,
          max_reads=READ_LIMIT, max_proofs=PROOF_LIMIT, deep=False, on_event=None):
    emit = on_event or (lambda _ev: None)
    template = "your sourced forensic brief" if answer_fields is None else dict.fromkeys(answer_fields)
    deep_hint = (
        "\nDeep autonomous investigation mode is active: follow leads systematically across funding, "
        "deployed programs/IDLs, CPI traces, cross-chain bridges, destination chains, address-poisoning "
        "checks, and Lean 4 proofs before delivering a comprehensive, evidence-cited forensic brief."
        if deep else ""
    )
    instructions = (
        PROMPT
        + deep_hint
        + "\nFirst call a read tool using the seed. Only after reading live evidence, return "
        + compact({"answer": template, "evidence": ["E1", "E2"]})
    )
    messages = [{"role": "system", "content": instructions},
                {"role": "user", "content": question + "\nSeed: " + compact(seed)}]
    profiles, traces, observations = {}, {}, []
    cached = {}
    proof_count = 0
    invalid_streak = 0
    status = "read_limit"
    read_fn = reader or read_tool
    verify_fn = verifier or verify_live_claim
    for step_idx in range(1, max_reads + max_proofs + 5):
        emit({"type": "thinking", "step": step_idx, "message": f"Reasoning step {step_idx}…"})
        try:
            raw = generate(messages)
        except ContextLimitError:
            if cached and answer_fields is None:
                emit({"type": "thinking", "step": step_idx, "message": "Synthesizing grounded brief from collected evidence…"})
                try:
                    raw = generate(_compact_history_for_final(messages, cached.values()))
                    decision = parse_decision(raw)
                    if isinstance(decision, dict) and isinstance(decision.get("answer"), str) and decision["answer"].strip():
                        refs = [r for r in (decision.get("evidence") or []) if r in cached.values()] or sorted(cached.values())
                        return {"status": "answered", "answer": decision["answer"], "evidence": refs, "observations": observations}
                except ContextLimitError:
                    pass
            status = "context_limit"
            break
        decision = parse_decision(raw)
        if isinstance(decision, dict) and set(decision) == {"answer", "evidence"}:
            answer = decision["answer"]
            if answer_fields is None:
                answer_valid = isinstance(answer, str) and bool(answer.strip())
            else:
                answer_valid = isinstance(answer, dict) and answer.keys() == set(answer_fields)
            references = decision["evidence"]
            if (answer_valid and isinstance(references, list)
                    and references and all(isinstance(ref, str) and ref in cached.values() for ref in references)):
                return {"status": "answered", **decision, "observations": observations}
            invalid_streak += 1
            if not cached:
                hint_tool = "trace" if "signature" in seed else "program" if "program" in seed else "account"
                hint_key = seed.get("signature") or seed.get("program") or seed.get("address") or seed.get("mint") or ""
                feedback = {
                    "error": f"No successful reads yet (attempt {invalid_streak}). Call a read tool first, for example "
                             + compact({"tool": hint_tool, "key": hint_key, **({"offset": 0} if hint_tool in ("trace", "program") else {})}),
                }
            else:
                feedback = {"error": f"Submit an analysis with evidence identifiers from successful reads (available: {sorted(cached.values())})."}
        elif isinstance(decision, dict) and set(decision) == {"verify"}:
            invalid_streak = 0
            if proof_count >= max_proofs:
                feedback = {"error": "Lean verification limit reached. Return your evidence-cited answer."}
            else:
                proof_count += 1
                emit({"type": "tool_start", "step": step_idx, "tool": "lean4", "key": decision["verify"].get("kind", "check"),
                      "message": f"Verifying {decision['verify'].get('kind', 'claim')} in Lean 4…"})
                verdict = verify_fn(decision["verify"], traces)
                observations.append({"verify": decision["verify"], "proof": verdict})
                emit({"type": "proof", "step": step_idx, "proof": verdict})
                feedback = {"proof": verdict}
        elif isinstance(decision, dict) and "tool" in decision:
            invalid_streak = 0
            key = compact(decision)
            if key in cached:
                feedback = {"evidence": cached[key], "cached": True}
            elif sum("request" in row for row in observations) == max_reads:
                feedback = {"error": "The read limit has been reached. Answer with the evidence already collected."}
            else:
                emit({"type": "tool_start", "step": step_idx, "tool": decision.get("tool"),
                      "key": str(decision.get("key") or ""),
                      "message": f"Running {decision.get('tool')} on {str(decision.get('key') or '')[:18]}…"})
                try:
                    result = read_fn(decision, profiles, traces)
                except (LookupError, OSError, RuntimeError, ValueError, sqlite3.Error) as error:
                    observations.append({"request": decision, "error": str(error)})
                    emit({"type": "tool_error", "step": step_idx, "tool": decision.get("tool"), "error": str(error)})
                    feedback = {"error": str(error)}
                else:
                    evidence = f"E{sum('evidence' in row for row in observations) + 1}"
                    cached[key] = evidence
                    observations.append({"evidence": evidence, "request": decision, "result": result})
                    emit({"type": "tool_done", "step": step_idx, "evidence": evidence,
                          "request": decision, "observations": list(observations)})
                    turn_proofs = verify_turn_evidence(decision, result, traces, observations, verify_fn, emit, step_idx)
                    feedback = {"evidence": evidence, "result": result}
                    if turn_proofs:
                        feedback["lean_checks"] = turn_proofs
        else:
            invalid_streak += 1
            feedback = {"error": f"Return one bare JSON read request, Lean verify request, or evidence-cited answer (attempt {invalid_streak})."}
        messages.extend([{"role": "assistant", "content": compact(decision) if decision is not None else "Invalid JSON."},
                         {"role": "user", "content": "Read result: " + compact(feedback)}])
    return {"status": status, "answer": None, "evidence": [], "observations": observations}


def adapter_metadata(read):
    from train_qwen4 import BASE, GGUF, REVISION

    provenance = json.loads(read("casebook-run.json"))
    try:
        config = json.loads(read("adapter_config.json"))
    except (FileNotFoundError, KeyError):
        config = {}
    if not isinstance(provenance, dict) or not isinstance(config, dict):
        raise ValueError("The saved adapter metadata is invalid.")
    base = config.get("base_model_name_or_path")
    revision = config.get("revision")
    digest = provenance.get("trained_sha256")
    if (not isinstance(digest, str) or not re.fullmatch("[a-f0-9]{64}", digest)
            or provenance.get("base", base) != BASE or base not in (None, BASE)):
        raise ValueError("The saved adapter does not identify the expected Qwen4 base and tensor digest.")
    for field, expected in (("base_revision", REVISION), ("gguf_file", GGUF)):
        if field in provenance and provenance[field] != expected:
            raise ValueError(f"The saved adapter has a different {field}.")
    if revision not in (None, REVISION):
        raise ValueError("The saved adapter configuration has a different base revision.")
    return provenance, {"base": BASE, "loaded_revision": REVISION,
                        "saved_revision_recorded": provenance.get("base_revision", revision) is not None,
                        "trained_sha256": digest}


@contextmanager
def live_generator(adapter, context):
    os.environ["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    from train_qwen4 import BASE, REVISION, gpu_model, restore_adapter

    with TemporaryDirectory() as directory:
        checkpoint = {"base": BASE, "loaded_revision": REVISION, "trained_sha256": None}
        folder = adapter
        if adapter is not None:
            if adapter.is_file():
                folder = Path(directory)
                with ZipFile(adapter) as archive:
                    provenance, checkpoint = adapter_metadata(archive.read)
                    name = "adapter_model.safetensors"
                    with archive.open(name) as source, (folder / name).open("wb") as target:
                        shutil.copyfileobj(source, target)
            else:
                provenance, checkpoint = adapter_metadata(lambda name: (folder / name).read_bytes())
        model, tokenizer = gpu_model(context)
        if adapter is not None:
            model = restore_adapter(model, folder, provenance)
        model.eval()

        import torch

        def generate(messages):
            inputs = tokenizer.apply_chat_template(
                messages, tokenize=True, add_generation_prompt=True, enable_thinking=False,
                reasoning_effort="off", return_tensors="pt", return_dict=True,
            ).to("cuda")
            size = int(inputs["input_ids"].shape[1])
            allowance = min(512, context - size)
            if allowance <= 0:
                raise ContextLimitError
            with torch.inference_mode():
                output = model.generate(**inputs, max_new_tokens=allowance, do_sample=False)
            return tokenizer.decode(output[0, size:], skip_special_tokens=True)

        yield generate, checkpoint


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adapter", type=Path, required=True)
    seed = parser.add_mutually_exclusive_group(required=True)
    seed.add_argument("--program")
    seed.add_argument("--signature")
    parser.add_argument("--context", type=int, default=8192)
    parser.add_argument("question")
    args = parser.parse_args()
    if (args.program is not None and not valid_key(args.program, 32)
            or args.signature is not None and not valid_key(args.signature, 64) or args.context < 1024):
        parser.error("Enter a valid program address or signature and a context of at least 1024 tokens.")
    seed = {"program": args.program} if args.program else {"signature": args.signature}
    try:
        with live_generator(args.adapter, args.context) as (generate, checkpoint):
            result = study(args.question, seed, generate)
            print(json.dumps({**result, "adapter": checkpoint}, indent=2, ensure_ascii=True, allow_nan=False))
    except (BadZipFile, ImportError, KeyError, OSError, RuntimeError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
