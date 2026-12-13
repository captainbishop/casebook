"""Generate publication-grade numbered investigative threads & structured forensic reports from Anadu evidence."""

from datetime import datetime, timezone
from hashlib import sha256
import json


def _short(val):
    s = str(val or "")
    return s[:8] + "…" + s[-6:] if len(s) > 18 else s


def _explorer_url(tool, key, req=None):
    if not key:
        return None
    ch = (req or {}).get("chain", "solana")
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


def build_investigation_report(question, answer, observations, *, assembled_case=None, proofs=None, model=None):
    """Synthesize a numbered investigative thread + executive Markdown dossier strictly grounded in observed receipts."""
    obs_list = observations or []
    proof_list = list(proofs or [])
    for o in obs_list:
        if "proof" in o and o["proof"] not in proof_list:
            proof_list.append(o["proof"])

    identities = []
    programs = []
    traces = []
    bridges = []
    multichains = []
    scorecards = []
    clusters = []
    poisoning = []
    archives = []
    receipts = []

    for o in obs_list:
        req = o.get("request")
        res = o.get("result")
        eid = o.get("evidence") or ""
        if not (isinstance(req, dict) and isinstance(res, dict)):
            continue
        tool = req.get("tool")
        key = str(req.get("key") or "")
        url = _explorer_url(tool, key, req)
        digest = sha256(json.dumps({"tool": tool, "key": key, "result": res}, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        receipts.append({"evidence": eid, "tool": tool, "key": key, "url": url, "sha256": digest})

        if tool == "identity":
            identities.append((eid, res))
        elif tool == "program":
            programs.append((eid, key, res))
        elif tool == "trace":
            traces.append((eid, key, req, res))
        elif tool in ("bridge", "bridge_agg"):
            bridges.append((eid, key, res))
        elif tool == "multichain":
            multichains.append((eid, key, res))
            for alert in res.get("poisoning_alerts") or []:
                poisoning.append((eid, key, alert))
        elif tool == "scorecard":
            scorecards.append((eid, res))
        elif tool == "cluster":
            clusters.append((eid, res))
        elif tool == "web_archive":
            archives.append((eid, key, res))

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    posts = []

    # 1/ Headline & Executive Finding
    lead_summary = (answer or "").strip() or f"Investigation summary for: {question}"
    posts.append(
        f"1/ Investigation Report ({now_iso})\n"
        f"Prompt: {question}\n\n"
        f"{lead_summary}"
    )

    # 2/ Identity, Naming & Program Attribution
    sec2 = []
    for eid, res in identities:
        if res.get("solana_owner"):
            sec2.append(f"- On-chain SNS `{res.get('domain')}` resolves to Solana owner `{res['solana_owner']}` [{eid}].")
        elif res.get("ethereum_address"):
            sec2.append(f"- ENS `{res.get('domain')}` resolves to Ethereum address `{res['ethereum_address']}` [{eid}].")
        elif res.get("provider") == "discord_id":
            sec2.append(f"- Discord ID `{res.get('snowflake')}` created `{res.get('created_at_utc')}` (timestamp only; does not prove wallet control) [{eid}].")
        elif res.get("kind") == "github_profile" and res.get("status") == "resolved":
            sec2.append(f"- Public GitHub profile `{res.get('handle')}` ({res.get('profile_url')}); self-declared lead only [{eid}].")
    for eid, key, res in programs:
        dep = res.get("deployment") or {}
        idl = (res.get("interface") or {}).get("status")
        sec2.append(
            f"- Program `{key}` deployed at slot `{dep.get('slot')}`, upgrade authority `{dep.get('upgrade_authority') or 'immutable'}`, "
            f"IDL status `{idl}`, verified build `{(res.get('verified_source') or {}).get('status', 'unverified')}` [{eid}]."
        )
    for eid, res in clusters:
        for c in (res.get("clusters") or [])[:4]:
            sec2.append(
                f"- Cluster `{c['cluster_id']}` ({c['size']} entities, highest proof tier: `{c['highest_evidence_tier']}`): "
                + ", ".join(f"`{_short(m)}`" for m in c.get("members") or []) + f" [{eid}]."
            )
    if sec2:
        posts.append("2/ Identity, Program Authority & Clustering\n" + "\n".join(sec2))

    # 3/ On-Chain Execution, Exploit Mechanics & Formal Proofs
    sec3 = []
    for eid, key, req, res in traces:
        if "instruction" in res:
            ix = res["instruction"]
            parsed = ix.get("rpc_parsed")
            if isinstance(parsed, str):
                sec3.append(f"- On-chain memo in `{_short(key)}` path `{ix.get('path')}` (slot `{res.get('slot')}`): \"{parsed[:260]}\" [{eid}].")
            else:
                sec3.append(f"- Instruction `{ix.get('path')}` in `{_short(key)}` invoked `{ix.get('program')}` [{eid}].")
        else:
            bc = (res.get("balance_check") or {}).get("status", "unavailable")
            sec3.append(f"- Finalized receipt `{_short(key)}` at slot `{res.get('slot')}` (success={res.get('success')}, Lean 4 native balance: `{bc}`) [{eid}].")
    for eid, res in scorecards:
        tots = res.get("totals") or {}
        sec3.append(
            f"- Exploit Scorecard across {res.get('transaction_count')} tx(s) (slots {res.get('slot_range')}): "
            f"flash-loan lenders `{res.get('flash_loan_protocols_detected') or 'none'}`, Jito MEV tips `{tots.get('jito_mev_tips_sol', '0')} SOL` [{eid}]."
        )
        for m in (res.get("mint_supply_breakdowns") or [])[:5]:
            sec3.append(f"  · {m['symbol']}: `{m['supply_event']}` (net supply `{m['net_supply_delta_ui']}`, gross debits `{m['gross_debits_ui']}`).")
    for p in proof_list:
        sec3.append(
            f"- Lean 4 formal check (`{p.get('kind') or p.get('claim')}`): **{p.get('status')}** "
            f"via `{p.get('theorem') or 'Casebook.lean'}`."
        )
    if sec3:
        posts.append(f"{len(posts) + 1}/ On-Chain Execution & Formal Verification\n" + "\n".join(sec3))

    # 4/ Cross-Chain Bridges, Destination Activity & Poisoning Filters
    sec4 = []
    for eid, key, res in bridges:
        pm = res.get("primary_match") if "primary_match" in res else res
        if not isinstance(pm, dict):
            continue
        if pm.get("order_id"):
            sec4.append(
                f"- Cross-chain fill `{pm.get('protocol')}` from `{_short(key)}`: `{pm.get('from_amount')} {pm.get('from_token')}` "
                f"→ `{pm.get('to_amount')} {pm.get('to_token')}` to `{pm.get('dest_address')}` on {pm.get('dest_chain')} "
                f"(fulfill `{pm.get('fulfill_tx')}`) [{eid}]."
            )
        elif pm.get("deposit"):
            dep = pm["deposit"]
            sec4.append(
                f"- Relay depository `{dep.get('instruction')}` in `{_short(key)}` (slot `{dep.get('slot')}`): "
                f"`{dep.get('amount_atomic')}` atomic to vault `{dep.get('vault')}` (requestId `{pm.get('request_id')}`) [{eid}]."
            )
        elif pm.get("messages"):
            m0 = pm["messages"][0]
            sec4.append(
                f"- Circle CCTP V2 `{_short(key)}`: destination domain `{m0.get('destination_domain')}`, attestation `{m0.get('attestation_status')}` [{eid}]."
            )
    for eid, key, res in multichains:
        ch = str(res.get("chain") or "evm").upper()
        if res.get("kind") == "tx":
            sec4.append(
                f"- {ch} tx `{key}` (block `{res.get('block')}`, status `{res.get('status')}`): "
                f"`{res.get('from')}` → `{res.get('to')}`, value `{res.get('value_native')}` [{eid}]."
            )
        elif res.get("kind") == "address":
            sec4.append(
                f"- {ch} wallet `{res.get('address')}` holds `{res.get('balance_native')} {res.get('symbol')}` "
                f"(nonce `{res.get('nonce')}`) [{eid}]."
            )
    for eid, key, alert in poisoning:
        sec4.append(
            f"- Address-poisoning spam filtered on `{_short(key)}`: lookalike sender `{alert.get('spoof_address')}` "
            f"mimicking `{alert.get('mimics')}` excluded from cluster [{eid}]."
        )
    if sec4:
        posts.append(f"{len(posts) + 1}/ Cross-Chain Movement & Counterparty Filtering\n" + "\n".join(sec4))

    # 5/ Evidence Appendix & Provenance
    app_lines = []
    for r in receipts:
        link = f" · {r['url']}" if r["url"] else ""
        app_lines.append(f"- [{r['evidence']}] `{r['tool']}` `{r['key']}`{link} (sha256: `{r['sha256'][:14]}…`)")
    if not app_lines:
        app_lines.append("- No live on-chain receipts were recorded in this thread yet.")
    g = (assembled_case or {}).get("graph") or {}
    if g.get("nodes"):
        app_lines.append(f"- Assembled graph scope: {len(g.get('nodes') or [])} entities, {len(g.get('edges') or [])} verified flow edges.")
    posts.append(f"{len(posts) + 1}/ Source Receipts & Reproducibility Appendix\n" + "\n".join(app_lines))

    thread_text = "\n\n---\n\n".join(posts)
    markdown = "\n".join([
        f"# Casebook Forensic Investigation Report",
        "",
        f"- **Generated**: {now_iso}",
        f"- **Agent**: {model or 'Anadu'}",
        f"- **Verified Reads**: {len(receipts)} · **Lean 4 Proofs**: {len(proof_list)}",
        "",
        *sum([[p, ""] for p in posts], []),
    ])
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "post_count": len(posts),
        "posts": posts,
        "thread_text": thread_text,
        "markdown": markdown,
        "receipt_count": len(receipts),
        "proof_count": len(proof_list),
    }
