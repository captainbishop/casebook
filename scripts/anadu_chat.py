"""Interactive Anadu investigation runner with live Solana tools, Lean 4 proofs, and optional LLM backend."""

import json
import os
import re
from urllib.request import Request, urlopen

from anadu_study import compact, read_tool, study, verify_live_claim
from evidence import valid_key


CCTP_TRANSMITTER = "CCTPV2Sm4AdWt5296sk4P66VBZ7bEhcARwFaaS9YPbeC"
B58_TOKEN = re.compile(r"\b[1-9A-HJ-NP-Za-km-z]{32,88}\b")
EVM_HASH = re.compile(r"\b0x[0-9a-fA-F]{64}\b")


def extract_seed(question, explicit_seed=None):
    seed = dict(explicit_seed) if isinstance(explicit_seed, dict) else {}
    sigs, addrs = [], []
    for token in B58_TOKEN.findall(question or ""):
        if valid_key(token, 64) and token not in sigs:
            sigs.append(token)
        elif valid_key(token, 32) and token not in addrs:
            addrs.append(token)
    evm = EVM_HASH.findall(question or "")
    if sigs and "signature" not in seed:
        seed["signature"] = sigs[0]
        if len(sigs) >= 2 and "target_signature" not in seed:
            seed["target_signature"] = sigs[1]
    if addrs and not ({"address", "program", "mint"} & seed.keys()):
        seed["address"] = addrs[0]
    if evm and "destination" not in seed:
        seed["destination"] = evm[0]
    return seed


def backend_status():
    api_url = (os.environ.get("ANADU_API_URL") or "").strip()
    if api_url:
        return {"mode": "remote_model", "model": os.environ.get("ANADU_MODEL") or "anadu-qwen4", "configured": True}
    return {"mode": "live_evidence_engine", "model": "Casebook Deterministic + Lean 4", "configured": False}


def remote_generator(api_url, api_key, model_name):
    endpoint = api_url.rstrip("/")
    if not endpoint.endswith("/chat/completions"):
        endpoint = endpoint + "/v1/chat/completions"

    def generate(messages):
        payload = json.dumps({
            "model": model_name, "messages": messages,
            "temperature": 0, "max_tokens": 512,
        }).encode("utf-8")
        headers = {"Content-Type": "application/json", "User-Agent": "Casebook/0.1"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        request = Request(endpoint, data=payload, headers=headers)
        with urlopen(request, timeout=90) as response:
            body = json.load(response)
        return body["choices"][0]["message"]["content"]

    return generate


def deterministic_investigate(question, seed, reader=None, verifier=None):
    """Run live Solana tool reads and Lean 4 checks deterministically when no GPU LLM endpoint is set."""
    read_fn = reader or read_tool
    verify_fn = verifier or verify_live_claim
    profiles, traces, observations, proofs = {}, {}, [], []
    lines = []

    def do_read(req):
        try:
            res = read_fn(req, profiles, traces)
        except Exception as error:
            observations.append({"request": req, "error": str(error)})
            return None, None
        eid = f"E{sum('evidence' in r for r in observations) + 1}"
        observations.append({"evidence": eid, "request": req, "result": res})
        return eid, res

    def do_verify(req):
        verdict = verify_fn(req, traces)
        observations.append({"verify": req, "proof": verdict})
        proofs.append(verdict)
        return verdict

    lower = (question or "").lower()
    sig = seed.get("signature")
    target_sig = seed.get("target_signature")
    addr = seed.get("program") or seed.get("address") or seed.get("mint")

    if sig:
        e1, tr = do_read({"tool": "trace", "key": sig, "offset": 0})
        if tr:
            bc = tr.get("balance_check") or {}
            lines.append(
                f"Finalized receipt {sig[:10]}… at slot {tr['slot']} ({'success' if tr.get('success') else 'failed'}). "
                f"Lean 4 native lamport check: {bc.get('status', 'unavailable')} [{e1}]."
            )
            pifs = tr.get("program_interfaces") or {}
            predating = [p for p, info in pifs.items() if info.get("trace_interface") in ("receipt_predates_deployment", "receipt_shares_deployment_slot")]
            if predating:
                lines.append(
                    f"Upgrade-slot warning: receipt slot {tr['slot']} predates or shares current deployment for "
                    + ", ".join(f"{p} (deployed slot {pifs[p].get('deployment_slot')})" for p in predating) + f" [{e1}]."
                )
            ix_page = tr.get("instructions") or {}
            all_ix = list(ix_page.get("items") or [])
            next_off = ix_page.get("next_offset")
            while next_off is not None and len(all_ix) < 24:
                _, more = do_read({"tool": "trace", "key": sig, "offset": next_off})
                if not more:
                    break
                all_ix.extend((more.get("instructions") or {}).get("items") or [])
                next_off = (more.get("instructions") or {}).get("next_offset")
            decoded_actions = [f"#{r['path']} {r['action'] or r['rpc_type']} ({r['program'][:8]}…)"
                               for r in all_ix if r.get("action") or r.get("rpc_type")]
            if decoded_actions:
                lines.append("Decoded execution path: " + ", ".join(decoded_actions[:10]) + f" ({len(all_ix)} total instructions).")

            tok_items = ((tr.get("balances") or {}).get("tokens") or {}).get("items") or []
            if len(tok_items) >= 2 and tok_items[0].get("mint") == tok_items[1].get("mint"):
                try:
                    d0, d1 = sorted([int(tok_items[0]["delta_atomic"]), int(tok_items[1]["delta_atomic"])])
                    if d0 < 0 < d1:
                        diff = -d0 - d1
                        verdict = do_verify({"kind": "signed_sum", "terms": [-d0, -d1], "value": diff})
                        lines.append(
                            f"Token {tok_items[0]['mint']}: debit {d0}, credit +{d1}, difference {diff} atomic units "
                            f"(Lean 4 {verdict.get('status')}: {verdict.get('theorem', 'signed_sum')}) [{e1}]."
                        )
                except (KeyError, TypeError, ValueError):
                    pass

            if CCTP_TRANSMITTER in pifs or "cctp" in lower or "bridge" in lower:
                eb, br = do_read({"tool": "bridge", "key": sig, **({"destination": seed["destination"]} if seed.get("destination") else {})})
                if br:
                    msgs = br.get("messages") or []
                    detail = f"domain {msgs[0].get('destination_domain')}, attestation {msgs[0].get('attestation_status')}" if msgs else br.get("status")
                    lines.append(f"Circle CCTP V2 bridge check: paths {br.get('transmitter_paths')}, {detail} [{eb}].")

        if target_sig:
            e2, tr2 = do_read({"tool": "trace", "key": target_sig, "offset": 0})
            if tr2:
                v = do_verify({"kind": "funding_order", "source": sig, "target": target_sig})
                lines.append(
                    f"Lean 4 funding chronology ({sig[:8]}… slot {tr['slot'] if tr else '?'} → {target_sig[:8]}… slot {tr2['slot']}): "
                    f"{v.get('status')} ({v.get('theorem', 'funding_order')}) [{e1}, {e2}]."
                )

    if addr:
        ea, acct = do_read({"tool": "account", "key": addr})
        eattr, attr = do_read({"tool": "attribution", "key": addr})
        if attr and attr.get("label"):
            lbl = attr["label"]
            lines.append(f"Attribution: {lbl['entity']} — {lbl['role']} ({attr['status']}) [{eattr}].")
        if acct and acct.get("exists"):
            if acct.get("executable"):
                ep, prog = do_read({"tool": "program", "key": addr, "offset": 0})
                if prog:
                    dep = prog.get("deployment") or {}
                    vs = prog.get("verified_source") or {}
                    ixs = prog.get("instructions") or {}
                    lines.append(
                        f"Executable program ({dep.get('loader')}), deployed @ slot {dep.get('slot')}, "
                        f"upgrade authority {dep.get('upgrade_authority') or 'immutable'}, "
                        f"IDL status {prog.get('interface', {}).get('status')} ({ixs.get('total', 0)} instructions), "
                        f"OtterSec verified build: {vs.get('status', 'unverified')} [{ep}]."
                    )
                    if prog.get("upgrade_diffs"):
                        lines.append(f"Observed {len(prog['upgrade_diffs'])} recorded deployment/IDL upgrade transition(s) [{ep}].")
            elif acct.get("decoded_account") and acct["decoded_account"].get("status") == "decoded":
                dec = acct["decoded_account"]
                fields = dec.get("fields") or {}
                preview = ", ".join(f"{k}={v}" for k, v in list(fields.items())[:8])
                lines.append(
                    f"Decoded Anchor PDA `{dec['account']}` owned by {acct['owner']} "
                    f"(trailing {dec.get('trailing_bytes', 0)}B): {preview} [{ea}]."
                )
                ep, prog = do_read({"tool": "program", "key": acct["owner"], "offset": 0})
                if prog:
                    dep = prog.get("deployment") or {}
                    lines.append(f"Owning program deployed @ slot {dep.get('slot')}, authority {dep.get('upgrade_authority') or 'immutable'} [{ep}].")
            elif acct.get("builtin"):
                b = acct["builtin"]
                exts = [e.get("extension") for e in b.get("extensions") or []]
                lines.append(
                    f"Built-in decoded {b.get('kind')} owned by {acct['owner']} "
                    + (f"(decimals={b.get('decimals')}, supply={b.get('supply')}) " if b.get("kind") == "token_mint" else "")
                    + (f"with Token-2022 extensions: {', '.join(exts)} " if exts else "")
                    + f"[{ea}]."
                )
                for ext in b.get("extensions") or []:
                    if ext.get("extension") == "transferFeeConfig":
                        fee = ((ext.get("state") or {}).get("newerTransferFee") or {}).get("transferFeeBasisPoints")
                        wauth = (ext.get("state") or {}).get("withdrawWithheldAuthority")
                        lines.append(f"Transfer fee extension: {fee} bps, withdraw authority {wauth} [{ea}].")
            else:
                epf, pf = do_read({"tool": "portfolio", "key": addr, "offset": 0})
                if pf:
                    lines.append(
                        f"Wallet portfolio: priced USD {pf.get('priced_wallet_assets_usd') or 'unavailable'} "
                        f"across {(pf.get('assets') or {}).get('total', 0)} assets ({pf.get('unpriced_assets', 0)} unpriced, "
                        f"status {pf.get('valuation_status')}) [{epf}]."
                    )
                earch, arch = do_read({"tool": "archive", "key": addr, "offset": 0})
                if arch:
                    cps = arch.get("counterparties") or []
                    lines.append(
                        f"Local SQLite archive: {len(cps)} archived counterparties, "
                        f"receipt counts {arch.get('coverage', {}).get('receipt_counts', {})} [{earch}]."
                    )
        elif acct and not acct.get("exists"):
            lines.append(f"Account {addr} does not exist at finalized slot {acct.get('slot')} [{ea}].")

    if not lines:
        lines.append(
            "Include a 32-byte Solana wallet, program, mint, or PDA address or a 64-byte transaction signature "
            "so Anadu can read finalized mainnet evidence and run Lean 4 checks."
        )

    cited = [row["evidence"] for row in observations if "evidence" in row]
    return {
        "mode": "live_evidence_engine",
        "model": "Casebook Deterministic + Lean 4",
        "question": question,
        "seed": seed,
        "status": "answered",
        "answer": "\n".join(lines),
        "evidence": cited,
        "observations": observations,
        "proofs": proofs,
    }


def investigate(question, seed=None, *, reader=None, verifier=None):
    if not isinstance(question, str) or not question.strip():
        raise ValueError("Enter a question for Anadu.")
    resolved_seed = extract_seed(question, seed)
    api_url = (os.environ.get("ANADU_API_URL") or "").strip()
    if api_url and resolved_seed:
        model_name = os.environ.get("ANADU_MODEL") or "anadu-qwen4"
        gen = remote_generator(api_url, os.environ.get("ANADU_API_KEY") or "", model_name)
        result = study(question.strip(), resolved_seed, gen, reader=reader, verifier=verifier)
        proofs = [row["proof"] for row in result["observations"] if "proof" in row]
        return {
            "mode": "remote_model",
            "model": model_name,
            "question": question.strip(),
            "seed": resolved_seed,
            "status": result["status"],
            "answer": result["answer"] or "Anadu reached its read limit without returning a grounded answer.",
            "evidence": result["evidence"],
            "observations": result["observations"],
            "proofs": proofs,
        }
    return deterministic_investigate(question.strip(), resolved_seed, reader=reader, verifier=verifier)
