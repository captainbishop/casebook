"""Generate publication-grade numbered investigative threads, 280-char social threads, and Markdown dossiers."""

from datetime import datetime, timezone
from hashlib import sha256
import json
import textwrap

from attribution import detect_cex_freeze_targets


def _short(val):
    s = str(val or "")
    return s[:8] + "…" + s[-6:] if len(s) > 18 else s


def _fmt_usd(val):
    try:
        num = float(val)
    except (TypeError, ValueError):
        return ""
    if num <= 0:
        return ""
    if num >= 1000:
        return f"${num:,.0f}"
    return f"${num:,.2f}"


def _explorer_url(tool, key, req=None):
    if not key:
        return None
    ch = str((req or {}).get("chain") or "solana").lower()
    if tool in ("trace", "bridge", "bridge_agg") and not key.startswith("0x"):
        return f"https://explorer.solana.com/tx/{key}"
    if tool in ("program", "account", "portfolio", "archive", "attribution", "auto_trace", "impersonator"):
        if key.startswith("0x"):
            return f"https://etherscan.io/address/{key}"
        return f"https://explorer.solana.com/address/{key}"
    if tool == "multichain":
        if ch == "bitcoin":
            return f"https://mempool.space/{'tx' if len(key) == 64 else 'address'}/{key}"
        if ch == "tron":
            return f"https://tronscan.org/#/address/{key}"
        base = {"arbitrum": "https://arbiscan.io", "base": "https://basescan.org"}.get(ch, "https://etherscan.io")
        return f"{base}/{'tx' if len(key) == 66 else 'address'}/{key}"
    return None


def _chunk_social_thread(sections, max_chars=280):
    """Split investigative sections into clean <=280-char numbered posts (1/N, 2/N, ...)."""
    raw_chunks = []
    # Reserve up to 8 chars for "12/12\n" prefix
    body_budget = max_chars - 8

    for sec in sections:
        text = str(sec or "").strip()
        if not text:
            continue
        # Strip leading "N/ " if already numbered so we re-number cleanly as "i/N"
        lines = text.splitlines()
        if lines and "/" in lines[0][:5]:
            first = lines[0]
            slash = first.find("/")
            if slash > 0 and first[:slash].isdigit():
                lines[0] = first[slash + 1:].lstrip()
        cleaned = "\n".join(lines).strip()
        if len(cleaned) <= body_budget:
            raw_chunks.append(cleaned)
            continue

        # Pack line-by-line, wrapping any single long line gracefully
        buf = ""
        for line in cleaned.splitlines():
            line = line.strip()
            if not line:
                continue
            pieces = [line] if len(line) <= body_budget else textwrap.wrap(
                line, width=body_budget, break_long_words=True, break_on_hyphens=False
            )
            for piece in pieces:
                candidate = f"{buf}\n{piece}" if buf else piece
                if len(candidate) <= body_budget:
                    buf = candidate
                else:
                    if buf:
                        raw_chunks.append(buf)
                    buf = piece
        if buf:
            raw_chunks.append(buf)

    total = len(raw_chunks) or 1
    result = []
    for idx, body in enumerate(raw_chunks, start=1):
        prefix = f"{idx}/{total} "
        allowed = max_chars - len(prefix)
        trimmed = body if len(body) <= allowed else body[: max(1, allowed - 1)].rstrip() + "…"
        result.append(prefix + trimmed)
    return result


def _collect_thread_inputs(question, answer, observations, *, messages=None, proofs=None):
    """Aggregate and deduplicate observations, proofs, and prompts across an entire multi-turn thread."""
    obs_all = []
    seen_obs = set()
    proof_all = []
    seen_proofs = set()

    def _add_proof(p):
        if not isinstance(p, dict):
            return
        sig = json.dumps(p, sort_keys=True, separators=(",", ":"))
        if sig not in seen_proofs:
            seen_proofs.add(sig)
            proof_all.append(p)

    def _add_obs(o):
        if not isinstance(o, dict):
            return
        if "proof" in o:
            _add_proof(o["proof"])
        req = o.get("request")
        res = o.get("result")
        if not (isinstance(req, dict) and isinstance(res, dict)):
            return
        dedup_key = (
            str(req.get("tool") or ""),
            str(req.get("key") or ""),
            str(req.get("chain") or ""),
            str(req.get("path") or ""),
            str(req.get("offset") or ""),
        )
        if dedup_key in seen_obs:
            return
        seen_obs.add(dedup_key)
        obs_all.append(o)

    user_prompts = []
    assistant_answers = []
    for m in messages or []:
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        txt = str(m.get("text") or "").strip()
        if role == "user" and txt:
            user_prompts.append(txt)
        elif role == "assistant":
            if txt:
                assistant_answers.append(txt)
            for p in m.get("proofs") or []:
                _add_proof(p)
            for o in m.get("observations") or []:
                _add_obs(o)

    for p in proofs or []:
        _add_proof(p)
    for o in observations or []:
        _add_obs(o)

    lead_q = (question or "").strip() or (user_prompts[0] if user_prompts else "On-chain investigation")
    lead_a = (answer or "").strip() or (assistant_answers[-1] if assistant_answers else "")
    return lead_q, lead_a, obs_all, proof_all, user_prompts


def build_investigation_report(
    question,
    answer,
    observations,
    *,
    assembled_case=None,
    proofs=None,
    model=None,
    messages=None,
):
    """Synthesize a publication-grade numbered investigative thread, 280-char social thread, and Markdown dossier."""
    lead_q, lead_a, obs_list, proof_list, user_prompts = _collect_thread_inputs(
        question, answer, observations, messages=messages, proofs=proofs
    )

    identities = []
    programs = []
    traces = []
    bridges = []
    multichains = []
    scorecards = []
    clusters = []
    poisoning = []
    archives = []
    attributions = []
    trench_scans = []
    raw_flow_edges = []
    receipts = []
    timeline = []
    chains_seen = set()
    total_usd = 0.0

    for idx, o in enumerate(obs_list, start=1):
        req = o.get("request")
        res = o.get("result")
        eid = o.get("evidence") or f"E{idx}"
        tool = str(req.get("tool") or "")
        key = str(req.get("key") or "")
        url = _explorer_url(tool, key, req)
        digest = sha256(
            json.dumps({"tool": tool, "key": key, "result": res}, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        receipts.append({"evidence": eid, "tool": tool, "key": key, "url": url, "sha256": digest})

        if tool == "identity":
            identities.append((eid, res))
        elif tool == "program":
            chains_seen.add("Solana")
            programs.append((eid, key, res))
        elif tool == "attribution":
            attributions.append((eid, key, res))
        elif tool == "trace":
            chains_seen.add("Solana")
            traces.append((eid, key, req, res))
            slot = res.get("slot")
            ts_str = res.get("block_time") or (f"Slot {slot}" if slot is not None else "Solana")
            timeline.append({
                "sort_key": (str(res.get("block_time") or ""), int(slot or 0), idx),
                "time_label": str(ts_str),
                "chain": "Solana",
                "from": _short(res.get("fee_payer") or "signer"),
                "to": _short(key),
                "amount": f"Fee {res.get('fee_lamports', 0)} lamports" if "fee_lamports" in res else "Tx execution",
                "tx": _short(key),
                "url": url or "",
                "evidence": eid,
            })
        elif tool in ("bridge", "bridge_agg"):
            chains_seen.add("Solana")
            bridges.append((eid, key, res))
            pm = res.get("primary_match") if "primary_match" in res else res
            if isinstance(pm, dict) and pm.get("order_id"):
                dest_ch = str(pm.get("dest_chain") or "EVM").title()
                chains_seen.add(dest_ch)
                amt_desc = f"{pm.get('from_amount')} {pm.get('from_token')} → {pm.get('to_amount')} {pm.get('to_token')}"
                timeline.append({
                    "sort_key": (str(pm.get("created_at") or ""), 0, idx),
                    "time_label": str(pm.get("created_at") or "Bridge fill"),
                    "chain": f"Solana → {dest_ch}",
                    "from": _short(key),
                    "to": _short(pm.get("dest_address") or dest_ch),
                    "amount": amt_desc,
                    "tx": _short(pm.get("fulfill_tx") or key),
                    "url": url or "",
                    "evidence": eid,
                })
        elif tool == "multichain":
            ch_label = str(res.get("chain") or req.get("chain") or "ethereum").title()
            chains_seen.add(ch_label)
            multichains.append((eid, key, res))
            usd_est = res.get("usd_estimate_total")
            if isinstance(usd_est, (int, float)) and usd_est > 0:
                total_usd += float(usd_est)
            for alert in res.get("poisoning_alerts") or []:
                poisoning.append((eid, key, alert))
            if res.get("kind") == "tx":
                blk = res.get("block")
                ts_label = res.get("timestamp") or (f"Block #{blk}" if blk is not None else ch_label)
                tts = res.get("token_transfers") or []
                if tts:
                    for t_idx, tt in enumerate(tts[:6]):
                        amt = f"{tt.get('amount_ui') or tt.get('value') or '?'} {tt.get('symbol') or 'TOKEN'}"
                        if usd_est and t_idx == 0:
                            amt += f" ({_fmt_usd(usd_est)})"
                        timeline.append({
                            "sort_key": (str(res.get("timestamp") or ""), int(blk or 0), idx * 10 + t_idx),
                            "time_label": str(ts_label),
                            "chain": ch_label,
                            "from": _short(tt.get("from") or res.get("from")),
                            "to": _short(tt.get("to") or res.get("to")),
                            "amount": amt,
                            "tx": _short(key),
                            "url": url or "",
                            "evidence": eid,
                        })
                        raw_flow_edges.append({
                            "source": tt.get("from") or res.get("from"),
                            "destination": tt.get("to") or res.get("to"),
                            "amount": tt.get("amount_ui") or tt.get("amount") or tt.get("value") or "",
                            "asset": tt.get("symbol") or tt.get("token") or "ERC20",
                            "chain": str(res.get("chain") or req.get("chain") or "ethereum").lower(),
                            "tx_hash": key,
                            "timestamp": str(res.get("timestamp") or ""),
                        })
                else:
                    amt = f"{res.get('value_native', 0)} {res.get('symbol') or 'ETH'}"
                    if usd_est:
                        amt += f" ({_fmt_usd(usd_est)})"
                    timeline.append({
                        "sort_key": (str(res.get("timestamp") or ""), int(blk or 0), idx),
                        "time_label": str(ts_label),
                        "chain": ch_label,
                        "from": _short(res.get("from")),
                        "to": _short(res.get("to")),
                        "amount": amt,
                        "tx": _short(key),
                        "url": url or "",
                        "evidence": eid,
                    })
                    raw_flow_edges.append({
                        "source": res.get("from"),
                        "destination": res.get("to"),
                        "amount": res.get("value_native") or "",
                        "asset": res.get("symbol") or "ETH",
                        "chain": str(res.get("chain") or req.get("chain") or "ethereum").lower(),
                        "tx_hash": key,
                        "timestamp": str(res.get("timestamp") or ""),
                    })
        elif tool in ("auto_trace", "graph"):
            for edge in res.get("edges") or []:
                if isinstance(edge, dict):
                    raw_flow_edges.append(edge)
        elif tool == "trench_scan":
            chains_seen.add("Solana")
            trench_scans.append((eid, key, res))
            for edge in (res.get("graph") or {}).get("edges") or []:
                if isinstance(edge, dict):
                    raw_flow_edges.append(edge)
        elif tool == "scorecard":
            chains_seen.add("Solana")
            scorecards.append((eid, res))
        elif tool == "cluster":
            clusters.append((eid, res))
        elif tool == "web_archive":
            archives.append((eid, key, res))

    # Also pull verified flow edges from the assembled graph if timeline is sparse
    graph_obj = (assembled_case or {}).get("graph") or {}
    graph_nodes = graph_obj.get("nodes") or []
    graph_edges = graph_obj.get("edges") or []
    for edge in graph_edges:
        if isinstance(edge, dict):
            raw_flow_edges.append(edge)

    cex_freeze_targets = detect_cex_freeze_targets(raw_flow_edges)
    seen_ft = {
        (t.get("exchange"), t.get("deposit_or_sender_address"), t.get("hot_wallet"), t.get("tx_hash"))
        for t in cex_freeze_targets
    }
    for _eid, _key, tres in trench_scans:
        for ft in (tres.get("cex_links") or {}).get("freeze_targets") or []:
            k_ft = (ft.get("exchange"), ft.get("deposit_or_sender_address"), ft.get("hot_wallet"), ft.get("tx_hash"))
            if k_ft not in seen_ft:
                seen_ft.add(k_ft)
                cex_freeze_targets.append(ft)
        for cf in (tres.get("cex_links") or {}).get("funding_sources") or []:
            k_ft = (cf.get("exchange"), cf.get("wallet"), cf.get("funder"), cf.get("signature"))
            if k_ft not in seen_ft:
                seen_ft.add(k_ft)
                cex_freeze_targets.append({
                    "exchange": cf.get("exchange"),
                    "venue_kind": "cex",
                    "hot_wallet": cf.get("funder"),
                    "hot_wallet_role": cf.get("role") or "CEX Hot Wallet",
                    "deposit_or_sender_address": cf.get("wallet"),
                    "pattern": "cex_funded_deployer" if cf.get("is_deployer") else "cex_funded_bundle_wallet",
                    "chain": "solana",
                    "asset": "SOL",
                    "amount": "",
                    "tx_hash": cf.get("signature") or "",
                    "timestamp_utc": "",
                    "confidence": "high_onchain_registry",
                })
    node_labels = {
        str(n.get("id")): (n.get("label") or _short(n.get("id")))
        for n in graph_nodes if isinstance(n, dict) and n.get("id")
    }
    if not timeline and graph_edges:
        for e_idx, edge in enumerate(graph_edges[:10], start=1):
            src = node_labels.get(str(edge.get("source")), _short(edge.get("source")))
            dst = node_labels.get(str(edge.get("target")), _short(edge.get("target")))
            amt = edge.get("label") or f"{edge.get('amount', '')} {edge.get('asset', '')}".strip() or "Flow"
            timeline.append({
                "sort_key": ("", e_idx, e_idx),
                "time_label": f"Hop {e_idx}",
                "chain": str(edge.get("chain") or "Multi-chain").title(),
                "from": src,
                "to": dst,
                "amount": amt,
                "tx": _short((edge.get("signatures") or [""])[0]),
                "url": "",
                "evidence": "Graph",
            })

    timeline.sort(key=lambda item: item["sort_key"])
    for item in timeline:
        item.pop("sort_key", None)

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    posts = []

    # 1/ Executive Summary & Scope Hook
    scope_bits = []
    if total_usd > 0:
        scope_bits.append(f"~{_fmt_usd(total_usd)} traced")
    if chains_seen:
        scope_bits.append(", ".join(sorted(chains_seen)))
    scope_bits.append(f"{len(receipts)} verified receipt(s)")
    if proof_list:
        verified_n = sum(1 for p in proof_list if p.get("status") == "verified")
        scope_bits.append(f"{verified_n}/{len(proof_list)} Lean 4 proof(s)")
    if poisoning:
        scope_bits.append(f"{len(poisoning)} spoof decoy(s) filtered")
    scope_bar = " · ".join(scope_bits)

    lead_summary = lead_a or f"Investigation summary for: {lead_q}"
    posts.append(
        f"1/ Forensic Investigation Summary ({now_iso})\n"
        f"Scope: {scope_bar}\n"
        f"Subject: {lead_q}\n\n"
        f"{lead_summary}"
    )

    # 2/ Chronological Fund-Flow Timeline
    if timeline:
        t_lines = []
        for h_idx, h in enumerate(timeline[:12], start=1):
            link = f" ({h['url']})" if h["url"] else ""
            t_lines.append(
                f"{h_idx}. [{h['time_label']} · {h['chain']}] {h['from']} → {h['to']} · {h['amount']} "
                f"· tx `{h['tx']}`{link} [{h['evidence']}]"
            )
        posts.append(f"{len(posts) + 1}/ Chronological Fund-Flow Timeline\n" + "\n".join(t_lines))

    # 3/ Attribution, Identity & Epistemic Separation
    onchain_facts = []
    offchain_leads = []
    for eid, res in identities:
        if res.get("solana_owner"):
            onchain_facts.append(f"- On-chain SNS `{res.get('domain')}` → `{res['solana_owner']}` [{eid}].")
        elif res.get("ethereum_address"):
            onchain_facts.append(f"- On-chain ENS `{res.get('domain')}` → `{res['ethereum_address']}` [{eid}].")
        elif res.get("provider") == "discord_id":
            offchain_leads.append(
                f"- Discord ID `{res.get('snowflake')}` created `{res.get('created_at_utc')}` (timestamp only; does not prove wallet control) [{eid}]."
            )
        elif res.get("kind") == "github_profile" and res.get("status") == "resolved":
            offchain_leads.append(
                f"- Public GitHub `{res.get('handle')}` ({res.get('profile_url')}); self-declared lead only [{eid}]."
            )
    for eid, key, res in attributions:
        lbl = res.get("label") if isinstance(res.get("label"), dict) else None
        if lbl:
            onchain_facts.append(
                f"- Attribution `{_short(key)}`: **{lbl.get('entity', 'unknown')}** ({lbl.get('role', 'entity')}, status `{res.get('status')}`) [{eid}]."
            )
    for eid, key, res in programs:
        dep = res.get("deployment") or {}
        idl = (res.get("interface") or {}).get("status")
        onchain_facts.append(
            f"- Program `{key}` deployed at slot `{dep.get('slot')}`, upgrade authority `{dep.get('upgrade_authority') or 'immutable'}`, "
            f"IDL `{idl}`, verified build `{(res.get('verified_source') or {}).get('status', 'unverified')}` [{eid}]."
        )
    for eid, res in clusters:
        for c in (res.get("clusters") or [])[:4]:
            onchain_facts.append(
                f"- Cluster `{c['cluster_id']}` ({c['size']} entities, proof tier `{c['highest_evidence_tier']}`): "
                + ", ".join(f"`{_short(m)}`" for m in c.get("members") or []) + f" [{eid}]."
            )
    for eid, key, res in archives:
        if res.get("snapshots"):
            offchain_leads.append(f"- Archived web snapshot for `{key}` ({len(res['snapshots'])} capture(s), off-chain context) [{eid}].")

    if onchain_facts or offchain_leads or poisoning:
        sec_attr = []
        if onchain_facts:
            sec_attr.append("Verified On-Chain Attribution:")
            sec_attr.extend(onchain_facts)
        if offchain_leads:
            sec_attr.append("Off-Chain Leads (Unverified Control):")
            sec_attr.extend(offchain_leads)
        if poisoning:
            sec_attr.append("Filtered Spoof / Address-Poisoning Decoys:")
            for eid, key, alert in poisoning[:6]:
                sec_attr.append(
                    f"- Excluded lookalike `{alert.get('spoof_address')}` mimicking `{alert.get('mimics')}` on `{_short(key)}` [{eid}]."
                )
        posts.append(f"{len(posts) + 1}/ Attribution, Clustering & Spoof Filtering\n" + "\n".join(sec_attr))

    # 4/ Cross-Chain Exits, Exploit Mechanics & Formal Proofs
    sec_mech = []
    for eid, key, res in bridges:
        pm = res.get("primary_match") if "primary_match" in res else res
        if not isinstance(pm, dict):
            continue
        if pm.get("order_id"):
            sec_mech.append(
                f"- Bridge `{pm.get('protocol')}` from `{_short(key)}`: `{pm.get('from_amount')} {pm.get('from_token')}` "
                f"→ `{pm.get('to_amount')} {pm.get('to_token')}` to `{pm.get('dest_address')}` on {pm.get('dest_chain')} "
                f"(fulfill `{pm.get('fulfill_tx')}`) [{eid}]."
            )
        elif pm.get("deposit"):
            dep = pm["deposit"]
            sec_mech.append(
                f"- Relay depository `{dep.get('instruction')}` in `{_short(key)}` (slot `{dep.get('slot')}`): "
                f"`{dep.get('amount_atomic')}` atomic to vault `{dep.get('vault')}` (requestId `{pm.get('request_id')}`) [{eid}]."
            )
        elif pm.get("messages"):
            m0 = pm["messages"][0]
            sec_mech.append(
                f"- Circle CCTP V2 `{_short(key)}`: destination domain `{m0.get('destination_domain')}`, attestation `{m0.get('attestation_status')}` [{eid}]."
            )
    for eid, key, res in multichains:
        ch = str(res.get("chain") or "evm").upper()
        if res.get("kind") == "address":
            sec_mech.append(
                f"- {ch} wallet `{res.get('address')}` holds `{res.get('balance_native')} {res.get('symbol')}` "
                f"(nonce `{res.get('nonce')}`) [{eid}]."
            )
    for eid, key, res in trench_scans:
        v = res.get("verdict") or {}
        b = res.get("bundling") or {}
        l = res.get("launch") or {}
        sec_mech.append(
            f"- Trench scan `{_short(key)}` ({res.get('venue', 'Solana')} · {res.get('token_program', 'SPL')}): "
            f"**{v.get('risk_level', 'CHECKED')} ({v.get('risk_score', 0)}/100)** — "
            f"`{b.get('bundled_wallet_count', 0)}` bundled wallet(s) acquired `{b.get('bundled_supply_pct', 0)}%` supply "
            f"(`{b.get('slot_0_buyer_count', 0)}` slot-0, `{len(b.get('shared_funder_rings') or [])}` shared-funder ring(s), "
            f"deployer `{l.get('deployer') or 'unknown'}`) [{eid}]."
        )
    for eid, res in scorecards:
        tots = res.get("totals") or {}
        sec_mech.append(
            f"- Exploit Scorecard ({res.get('transaction_count')} tx, slots {res.get('slot_range')}): "
            f"flash loans `{res.get('flash_loan_protocols_detected') or 'none'}`, Jito tips `{tots.get('jito_mev_tips_sol', '0')} SOL` [{eid}]."
        )
        for m in (res.get("mint_supply_breakdowns") or [])[:5]:
            sec_mech.append(f"  · {m['symbol']}: `{m['supply_event']}` (net `{m['net_supply_delta_ui']}`, debits `{m['gross_debits_ui']}`).")
    for eid, key, req, res in traces:
        if "instruction" in res:
            ix = res["instruction"]
            parsed = ix.get("rpc_parsed")
            if isinstance(parsed, str):
                sec_mech.append(f"- On-chain memo `{_short(key)}` #{ix.get('path')} (slot `{res.get('slot')}`): \"{parsed[:220]}\" [{eid}].")
    for p in proof_list:
        sec_mech.append(
            f"- Lean 4 check (`{p.get('kind') or p.get('claim')}`): **{p.get('status')}** via `{p.get('theorem') or 'Casebook.lean'}`."
        )
    if sec_mech:
        posts.append(f"{len(posts) + 1}/ Cross-Chain Exits, Mechanics & Lean 4 Verification\n" + "\n".join(sec_mech))

    if cex_freeze_targets:
        ft_lines = []
        for ft in cex_freeze_targets[:12]:
            ft_lines.append(
                f"- **{ft.get('exchange')}** (`{ft.get('pattern')}`, {str(ft.get('chain') or '').upper()}): "
                f"subject/deposit `{ft.get('deposit_or_sender_address')}` ↔ hot wallet `{ft.get('hot_wallet')}`"
                + (f" · `{ft.get('amount')} {ft.get('asset')}`" if ft.get("amount") else "")
                + (f" · tx `{_short(ft.get('tx_hash'))}`" if ft.get("tx_hash") else "")
            )
        posts.append(f"{len(posts) + 1}/ Exchange Freeze & Subpoena Targets\n" + "\n".join(ft_lines))

    # 5/ Source Receipts & Reproducibility Appendix
    app_lines = []
    for r in receipts:
        link = f" · {r['url']}" if r["url"] else ""
        app_lines.append(f"- [{r['evidence']}] `{r['tool']}` `{r['key']}`{link} (sha256: `{r['sha256'][:14]}…`)")
    if not app_lines:
        app_lines.append("- No live on-chain receipts were recorded in this thread yet.")
    if graph_nodes:
        app_lines.append(f"- Mapped flow graph: {len(graph_nodes)} entities, {len(graph_edges)} verified flow edges.")
    posts.append(f"{len(posts) + 1}/ Source Receipts & Reproducibility Appendix\n" + "\n".join(app_lines))

    thread_text = "\n\n---\n\n".join(posts)
    social_posts = _chunk_social_thread(posts, max_chars=280)
    social_thread_text = "\n\n---\n\n".join(social_posts)

    # Structured Markdown Dossier with Chronological Table
    md_lines = [
        "# Casebook Forensic Investigation Dossier",
        "",
        f"- **Generated**: {now_iso}",
        f"- **Engine**: {model or 'Anadu'}",
        f"- **Scope**: {scope_bar}",
        f"- **Turns Synthesized**: {max(1, len(user_prompts))} · **Receipts**: {len(receipts)} · **Lean 4 Proofs**: {len(proof_list)}",
        "",
    ]
    if timeline:
        md_lines.extend([
            "## Chronological Fund-Flow Table",
            "",
            "| # | Time / Block | Chain | From → To | Amount | Tx / Receipt |",
            "|---|---|---|---|---|---|",
        ])
        for h_idx, h in enumerate(timeline, start=1):
            tx_cell = f"[`{h['tx']}`]({h['url']})" if h["url"] else f"`{h['tx']}`"
            md_lines.append(
                f"| {h_idx} | {h['time_label']} | {h['chain']} | `{h['from']}` → `{h['to']}` | {h['amount']} | {tx_cell} ({h['evidence']}) |"
            )
        md_lines.append("")

    for p in posts:
        md_lines.extend([p, ""])

    markdown = "\n".join(md_lines)

    # Dedicated ZachXBT / Law-Enforcement & Exchange Freeze Dossier
    le_lines = [
        "# Law-Enforcement & Exchange Freeze Dossier",
        "",
        f"- **Generated (UTC)**: {now_iso}",
        f"- **Verification Engine**: Casebook ({model or 'Anadu'}) + Lean 4 (`proofs/Casebook.lean`)",
        f"- **Case Subject**: {lead_q}",
        f"- **Scope**: {scope_bar}",
        f"- **Actionable Exchange / Mixer Leads**: {len(cex_freeze_targets)}",
        "",
        "## 1. Executive Summary & Exploit / Rug Mechanics",
        "",
        lead_summary,
        "",
        "## 2. Exchange Freeze & Subpoena Target Table",
        "",
    ]
    if cex_freeze_targets:
        le_lines.extend([
            "| Exchange / Venue | Pattern | Deposit / Subject Address | Hot Wallet | Chain | Asset & Amount | Tx Hash | UTC Time |",
            "|---|---|---|---|---|---|---|---|",
        ])
        for ft in cex_freeze_targets:
            amt_str = f"{ft.get('amount')} {ft.get('asset')}".strip() or "—"
            le_lines.append(
                f"| {ft.get('exchange') or '—'} | `{ft.get('pattern') or '—'}` | "
                f"`{ft.get('deposit_or_sender_address') or '—'}` | `{ft.get('hot_wallet') or '—'}` | "
                f"{str(ft.get('chain') or '—').upper()} | {amt_str} | "
                f"`{ft.get('tx_hash') or '—'}` | {ft.get('timestamp_utc') or '—'} |"
            )
    else:
        le_lines.append(
            "_No direct known CEX hot-wallet or 1-hop deposit-sweep matches were observed in the current hops. "
            "Run additional outgoing trace hops or check bridge destination wallets to reach exchange off-ramps._"
        )
    le_lines.extend(["", "## 3. Lean 4 Formally Verified Accounting Ledger", ""])
    if proof_list:
        le_lines.extend([
            "| Claim | Status | Lean 4 Theorem | Target / Exact Atomic Inputs |",
            "|---|---|---|---|",
        ])
        for p in proof_list:
            inp_str = (
                f"terms={p['terms']} -> {p.get('value')}"
                if p.get("terms") is not None
                else (str(p.get("signature") or p.get("tx") or p.get("mint") or "—"))
            )
            le_lines.append(
                f"| `{p.get('kind') or p.get('claim') or 'proof'}` | **{p.get('status') or 'unresolved'}** | "
                f"`{p.get('theorem') or 'Casebook.lean'}` | `{inp_str}` |"
            )
    else:
        le_lines.append("_No formal Lean 4 claims were recorded in this session._")

    le_lines.extend([
        "",
        "## 4. Epistemic Boundary (Cryptographic Proof vs Behavioral & Off-Chain Leads)",
        "",
        "- **Confirmed On-Chain & Lean 4 Proof**: Finalized transaction signatures, slot/block ordering, exact integer atomic balance deltas, mint/freeze/upgrade authorities, and verified Lean 4 theorems.",
        "- **Behavioral & Off-Chain Leads (Requires Subpoena / KYC Corroboration)**: Shared SOL funder rings, Jito-tipped same-slot bundling, archived web captures, social handles, and Discord/GitHub selectors.",
        f"- **Filtered Spoof / Address-Poisoning Decoys**: {len(poisoning)} lookalike dust transfer(s) excluded from loss totals.",
        "",
        "## 5. SHA-256 Reproducibility & Raw Receipt Appendix",
        "",
    ])
    for r in receipts:
        le_lines.append(f"- `[{r['evidence']}]` `{r['tool']}` `{r['key']}` — sha256: `{r['sha256']}`")
    if not receipts:
        le_lines.append("- No raw receipts recorded.")
    law_enforcement_brief = "\n".join(le_lines)

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "post_count": len(posts),
        "posts": posts,
        "thread_text": thread_text,
        "social_post_count": len(social_posts),
        "social_posts": social_posts,
        "social_thread_text": social_thread_text,
        "timeline": timeline,
        "cex_freeze_targets": cex_freeze_targets,
        "law_enforcement_brief": law_enforcement_brief,
        "markdown": markdown,
        "receipt_count": len(receipts),
        "proof_count": len(proof_list),
        "metrics": {
            "total_usd": round(total_usd, 2),
            "chains": sorted(chains_seen),
            "hop_count": len(timeline),
            "receipt_count": len(receipts),
            "proof_count": len(proof_list),
            "spoof_count": len(poisoning),
            "freeze_target_count": len(cex_freeze_targets),
            "node_count": len(graph_nodes),
            "edge_count": len(graph_edges),
        },
    }
