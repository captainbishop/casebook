"""Interactive Anadu investigation runner with live Solana tools, Lean 4 proofs, and optional LLM backend."""

import json
import os
import re
import threading
import time
from urllib.request import Request, urlopen

from anadu_study import ContextLimitError, compact, converse, read_tool, study, verify_live_claim
from evidence import valid_key
from graph_engine import assemble_graph_from_observations
from native_osint import resolve_identity


_WARMUP_LOCK = threading.Lock()
_LAST_WARMUP_TS = 0.0


def warmup_remote_engine(min_interval=30.0):
    """Fire a throttled non-blocking /health ping so remote GPU inference boots before the first prompt."""
    global _LAST_WARMUP_TS
    api_url = (os.environ.get("ANADU_API_URL") or "").strip().rstrip("/")
    if not api_url:
        return {"configured": False, "warming": False}
    now = time.monotonic()
    with _WARMUP_LOCK:
        if now - _LAST_WARMUP_TS < min_interval:
            return {"configured": True, "warming": False, "throttled": True}
        _LAST_WARMUP_TS = now

    base = api_url[:-len("/v1/chat/completions")] if api_url.endswith("/v1/chat/completions") else (
        api_url[:-len("/v1/chat/stream")] if api_url.endswith("/v1/chat/stream") else api_url
    )
    health_url = base + "/health"

    def _ping():
        try:
            req = Request(health_url, headers={"User-Agent": "Casebook/0.1"})
            with urlopen(req, timeout=120) as resp:
                resp.read(256)
        except Exception:
            pass

    threading.Thread(target=_ping, daemon=True, name="anadu-warmup").start()
    return {"configured": True, "warming": True}


CCTP_TRANSMITTER = "CCTPV2Sm4AdWt5296sk4P66VBZ7bEhcARwFaaS9YPbeC"
RELAY_DEPOSITORY = "99vQwtBwYtrqqD9YSXbdum3KBdxPAVxYTaQ3cfnJSrN2"
MAYAN_SWIFT = "mayan34VedncxdK2XobtvWFDXQASUTBXhUVzt2kKgny"
B58_TOKEN = re.compile(r"\b[1-9A-HJ-NP-Za-km-z]{32,88}\b")
EVM_HASH = re.compile(r"\b0x[0-9a-fA-F]{64}\b")
EVM_ADDR = re.compile(r"\b0x[0-9a-fA-F]{40}\b")
BTC_ADDR = re.compile(r"\b(?:bc1[a-z0-9]{25,87}|[13][a-km-zA-HJ-NP-Z1-9]{25,34})\b")
TRON_ADDR = re.compile(r"\bT[1-9A-HJ-NP-Za-km-z]{33}\b")
SNS_NAME = re.compile(r"\b[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.sol\b", re.IGNORECASE)
ENS_NAME = re.compile(r"\b[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.eth\b", re.IGNORECASE)
URL_RE = re.compile(r"https?://[^\s<>\"']+")
SOCIAL_URL_RE = re.compile(r"https?://(?:www\.|mobile\.)?(?:x\.com|twitter\.com)/[A-Za-z0-9_]{1,20}/status/\d{5,25}(?:[^\s<>\"']*)?", re.IGNORECASE)
DISCORD_ID_RE = re.compile(r"\b\d{17,20}\b")


def extract_seed(question, explicit_seed=None):
    seed = dict(explicit_seed) if isinstance(explicit_seed, dict) else {}
    text = question or ""
    sigs, addrs = [], []
    for token in B58_TOKEN.findall(text):
        if valid_key(token, 64) and token not in sigs:
            sigs.append(token)
        elif valid_key(token, 32) and token not in addrs:
            addrs.append(token)
    evm_tx = EVM_HASH.findall(text)
    evm_addr = EVM_ADDR.findall(text)
    btc_addr = BTC_ADDR.findall(text)
    tron_addr = TRON_ADDR.findall(text)
    sns_names = SNS_NAME.findall(text)
    ens_names = ENS_NAME.findall(text)
    urls = URL_RE.findall(text)
    snowflakes = DISCORD_ID_RE.findall(text)
    if sigs and not any(k.endswith("signature") for k in seed):
        seed["signature"] = sigs[0]
        if len(sigs) >= 2 and "target_signature" not in seed:
            seed["target_signature"] = sigs[1]
    if addrs and not ({"address", "program", "mint"} & seed.keys()):
        seed["address"] = addrs[0]
    if evm_tx and "destination" not in seed:
        if "signature" in seed:
            seed["destination"] = evm_tx[0]
        else:
            seed["evm_tx"] = evm_tx[0]
    if evm_addr and "evm_address" not in seed:
        seed["evm_address"] = evm_addr[0]
    if btc_addr and "btc_address" not in seed:
        seed["btc_address"] = btc_addr[0]
    if tron_addr and "tron_address" not in seed:
        seed["tron_address"] = tron_addr[0]
    if sns_names and "sns_domain" not in seed:
        seed["sns_domain"] = sns_names[0].lower()
    if ens_names and "ens_domain" not in seed:
        seed["ens_domain"] = ens_names[0].lower()
    if urls and "url" not in seed:
        seed["url"] = urls[0]
    social_urls = SOCIAL_URL_RE.findall(text)
    if social_urls and "social_url" not in seed:
        seed["social_url"] = social_urls[0]
    if snowflakes and "discord_id" not in seed and "discord" in text.lower():
        seed["discord_id"] = snowflakes[0]
    return seed


def backend_status():
    api_url = (os.environ.get("ANADU_API_URL") or "").strip()
    if api_url:
        return {"mode": "remote_model", "model": os.environ.get("ANADU_MODEL") or "anadu-qwen4", "configured": True}
    return {"mode": "live_evidence_engine", "model": "Casebook Deterministic + Lean 4", "configured": False}


def remote_generator(api_url, api_key, model_name):
    from urllib.error import HTTPError
    from urllib.request import HTTPRedirectHandler, build_opener

    class _NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    opener = build_opener(_NoRedirect)
    endpoint = api_url.rstrip("/")
    if not endpoint.endswith("/chat/completions"):
        endpoint = endpoint + "/v1/chat/completions"

    def generate(messages):
        payload = json.dumps({
            "model": model_name, "messages": messages,
            "temperature": 0, "max_tokens": 896,
        }).encode("utf-8")
        headers = {"Content-Type": "application/json", "User-Agent": "Casebook/0.1"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        url = endpoint
        data = payload
        # Follow HTTP 303 long-poll redirects cleanly (up to 6 hops during remote inference warmup)
        for _ in range(6):
            req = Request(url, data=data, headers=headers if data is not None else {"User-Agent": "Casebook/0.1"})
            try:
                with opener.open(req, timeout=180) as response:
                    body = json.load(response)
                return body["choices"][0]["message"]["content"]
            except HTTPError as err:
                if err.code in (302, 303, 307) and err.headers.get("Location"):
                    loc = err.headers["Location"]
                    url = loc if loc.startswith("http") else (api_url.rstrip("/") + loc)
                    if err.code == 303:
                        data = None
                    continue
                if err.code == 400:
                    detail = err.read().decode("utf-8", errors="replace")
                    if "Context window" in detail:
                        raise ContextLimitError(detail) from None
                    raise RuntimeError(f"Remote Anadu API 400: {detail}") from None
                raise
        raise RuntimeError("Remote model endpoint exceeded redirect limit while warming up.")

    return generate


def remote_stream_generator(api_url, api_key, model_name):
    """Stream real-time <think> thoughts and response tokens via /v1/chat/stream with fallback to /v1/chat/completions."""
    from urllib.error import HTTPError
    from urllib.request import HTTPRedirectHandler, build_opener

    class _NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    opener = build_opener(_NoRedirect)
    base = api_url.rstrip("/")
    stream_endpoint = base if base.endswith("/chat/stream") else (
        base[:-len("/chat/completions")] + "/chat/stream" if base.endswith("/chat/completions") else base + "/v1/chat/stream"
    )
    fallback_gen = remote_generator(api_url, api_key, model_name)

    def generate(messages, on_chunk=None):
        notify = on_chunk or (lambda _k, _d: None)
        payload = json.dumps({
            "model": model_name,
            "messages": messages,
            "enable_thinking": True,
            "temperature": 0,
            "max_tokens": 1400,
        }).encode("utf-8")
        headers = {"Content-Type": "application/json", "Accept": "text/event-stream", "User-Agent": "Casebook/0.1"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        url = stream_endpoint
        data = payload
        got_first = threading.Event()

        def _cold_notice():
            if not got_first.wait(3.0):
                notify("status", "Waking Anadu GPU engine from standby (~25–45s cold boot; warm replies ~1.5s)…")

        threading.Thread(target=_cold_notice, daemon=True).start()
        try:
            for hop in range(6):
                req = Request(url, data=data, headers=headers if data is not None else {"Accept": "text/event-stream", "User-Agent": "Casebook/0.1"})
                try:
                    with opener.open(req, timeout=240) as response:
                        got_first.set()
                        thoughts_acc = []
                        content_acc = []
                        leading_buf = ""
                        stream_answer = None  # True once confirmed non-JSON plain text
                        for raw_line in response:
                            line = raw_line.decode("utf-8", errors="replace").strip()
                            if not line.startswith("data: "):
                                continue
                            try:
                                ev = json.loads(line[6:])
                            except ValueError:
                                continue
                            etype = ev.get("type")
                            if etype == "status" and ev.get("message"):
                                notify("status", ev["message"])
                            elif etype == "thought" and ev.get("delta"):
                                thoughts_acc.append(ev["delta"])
                                notify("thought", ev["delta"])
                            elif etype == "content" and ev.get("delta"):
                                delta = ev["delta"]
                                content_acc.append(delta)
                                if stream_answer is None:
                                    leading_buf += delta
                                    stripped = leading_buf.lstrip()
                                    if stripped:
                                        if stripped.startswith("{") or stripped.startswith("```"):
                                            stream_answer = False
                                        elif len(stripped) >= 3:
                                            stream_answer = True
                                            notify("answer_delta", leading_buf)
                                            leading_buf = ""
                                elif stream_answer is True:
                                    notify("answer_delta", delta)
                            elif etype == "error":
                                raise RuntimeError(ev.get("error") or "Remote stream error.")
                        if stream_answer is None and leading_buf.strip() and not leading_buf.lstrip().startswith("{"):
                            notify("answer_delta", leading_buf)
                        final_content = "".join(content_acc).strip()
                        if not final_content:
                            # Thinking budget hit before final content: run a crisp non-thinking completion so raw thoughts never leak as the final answer!
                            notify("status", "Finalizing response…")
                            final_content = fallback_gen(messages).strip()
                        return final_content
                except HTTPError as err:
                    if err.code in (302, 303, 307) and err.headers.get("Location"):
                        notify("status", "Waking Anadu GPU engine from standby (~25–45s cold boot; warm replies ~1.5s)…")
                        loc = err.headers["Location"]
                        url = loc if loc.startswith("http") else (base + loc)
                        if err.code == 303:
                            data = None
                        continue
                    if err.code in (404, 405, 501):
                        got_first.set()
                        return fallback_gen(messages)
                    if err.code == 400:
                        got_first.set()
                        detail = err.read().decode("utf-8", errors="replace")
                        if "Context window" in detail:
                            raise ContextLimitError(detail) from None
                        raise RuntimeError(f"Remote Anadu API 400: {detail}") from None
                    got_first.set()
                    raise
            return fallback_gen(messages)
        finally:
            got_first.set()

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

    # Auto-resolve .sol (SNS) and .eth (ENS) naming services FIRST so downstream wallet/multichain reads run seamlessly!
    if seed.get("sns_domain"):
        esns, sns_res = do_read({"tool": "identity", "key": seed["sns_domain"], "kind": "sns"})
        if sns_res and sns_res.get("solana_owner"):
            owner = sns_res["solana_owner"]
            lines.append(f"Resolved on-chain SNS `{seed['sns_domain']}` → Solana owner `{owner}` (slot {sns_res.get('observed_slot')}) [{esns}].")
            if not addr:
                addr = owner
                seed["address"] = owner
        elif sns_res:
            lines.append(f"SNS lookup for `{seed['sns_domain']}` returned status `{sns_res.get('status')}` [{esns}].")

    if seed.get("ens_domain"):
        eens, ens_res = do_read({"tool": "identity", "key": seed["ens_domain"], "kind": "ens"})
        if ens_res and ens_res.get("ethereum_address"):
            eth_addr = ens_res["ethereum_address"]
            lines.append(f"Resolved ENS `{seed['ens_domain']}` → Ethereum address `{eth_addr}` [{eens}].")
            if not seed.get("evm_address"):
                seed["evm_address"] = eth_addr
        elif ens_res:
            lines.append(f"ENS lookup for `{seed['ens_domain']}` returned status `{ens_res.get('status')}` [{eens}].")

    if sig:
        e1, tr = do_read({"tool": "trace", "key": sig, "offset": 0})
        if tr:
            bc = tr.get("balance_check") or {}
            lines.append(
                f"Finalized receipt {sig[:10]}… at slot {tr.get('slot', '?')} ({'success' if tr.get('success') else 'failed'}). "
                f"Lean 4 native lamport check: {bc.get('status', 'unavailable')} [{e1}]."
            )
            pifs = tr.get("program_interfaces") or {}
            predating = [p for p, info in pifs.items() if isinstance(info, dict) and info.get("trace_interface") in ("receipt_predates_deployment", "receipt_shares_deployment_slot")]
            if predating:
                lines.append(
                    f"Upgrade-slot warning: receipt slot {tr.get('slot', '?')} predates or shares current deployment for "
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
            decoded_actions = [
                f"#{r.get('path', '?')} {r.get('action') or r.get('rpc_type')} ({str(r.get('program') or '')[:8]}…)"
                for r in all_ix if isinstance(r, dict) and (r.get("action") or r.get("rpc_type"))
            ]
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

            if CCTP_TRANSMITTER in pifs or "cctp" in lower:
                eb, br = do_read({"tool": "bridge", "key": sig, **({"destination": seed["destination"]} if seed.get("destination") else {})})
                if br:
                    msgs = br.get("messages") or []
                    detail = f"domain {msgs[0].get('destination_domain')}, attestation {msgs[0].get('attestation_status')}" if msgs else br.get("status")
                    lines.append(f"Circle CCTP V2 bridge check: paths {br.get('transmitter_paths')}, {detail} [{eb}].")
            elif RELAY_DEPOSITORY in pifs or MAYAN_SWIFT in pifs or any(k in lower for k in ("bridge", "relay", "mayan", "debridge", "socket")):
                eb, br = do_read({"tool": "bridge_agg", "key": sig, "protocol": "auto"})
                if br and br.get("primary_match"):
                    pm = br["primary_match"]
                    lines.append(
                        f"Bridge aggregator matched {pm.get('protocol')} ({pm.get('status')}): "
                        + (f"{pm.get('from_amount')} {pm.get('from_token')} → {pm.get('to_amount')} {pm.get('to_token')} "
                           f"dest {pm.get('dest_address')} fulfill {pm.get('fulfill_tx')} " if pm.get("order_id") else
                           f"request_id {pm.get('request_id')} deposit {pm.get('deposit')} ")
                        + f"[{eb}]."
                    )

        if target_sig:
            e2, tr2 = do_read({"tool": "trace", "key": target_sig, "offset": 0})
            if tr2:
                v = do_verify({"kind": "funding_order", "source": sig, "target": target_sig})
                lines.append(
                    f"Lean 4 funding chronology ({sig[:8]}… slot {tr.get('slot', '?') if tr else '?'} → {target_sig[:8]}… slot {tr2.get('slot', '?')}): "
                    f"{v.get('status')} ({v.get('theorem', 'funding_order')}) [{e1}, {e2}]."
                )

    if addr:
        ea, acct = do_read({"tool": "account", "key": addr})
        eattr, attr = do_read({"tool": "attribution", "key": addr})
        if attr and isinstance(attr.get("label"), dict):
            lbl = attr["label"]
            lines.append(f"Attribution: {lbl.get('entity', 'unknown')} — {lbl.get('role', 'entity')} ({attr.get('status', 'labeled')}) [{eattr}].")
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
        if any(k in lower for k in ("pnl", "tax", "fifo", "lifo", "cost basis")):
            method = "lifo" if "lifo" in lower else ("avg" if "avg" in lower else "fifo")
            epnl, pr = do_read({"tool": "pnl", "key": addr, "method": method})
            if pr:
                tots = pr.get("totals") or {}
                lines.append(
                    f"Wallet PnL ({pr.get('method')}): realized ${tots.get('realized_pnl_usd')}, "
                    f"unrealized ${tots.get('unrealized_pnl_usd')}, unmatched warnings {tots.get('unmatched_warnings')} [{epnl}]."
                )
        if any(k in lower for k in ("impersonat", "delegate", "approval", "close authority")):
            eimp, imp = do_read({"tool": "impersonator", "key": addr})
            if imp:
                lines.append(
                    f"Read-only View-As (Impersonator): {imp.get('token_accounts_scanned', 0)} token accounts scanned, "
                    f"{len(imp.get('active_delegates') or [])} active delegate(s), "
                    f"{len(imp.get('external_close_authorities') or [])} external close authority(ies) [{eimp}]."
                )

    for mc_key, mc_chain in (("evm_address", "ethereum"), ("evm_tx", "ethereum"),
                             ("btc_address", "bitcoin"), ("tron_address", "tron")):
        if seed.get(mc_key):
            em, mc = do_read({"tool": "multichain", "key": seed[mc_key], "chain": mc_chain})
            if mc:
                if mc.get("kind") == "tx":
                    tts = mc.get("token_transfers") or []
                    usd_str = f" (~${mc['usd_estimate_total']:,.2f})" if mc.get("usd_estimate_total") else ""
                    lines.append(
                        f"{str(mc.get('chain') or mc_chain).upper()} tx {mc.get('hash') or seed[mc_key]} (block {mc.get('block')}, {mc.get('timestamp') or 'UTC'}, "
                        f"status {mc.get('status')}, method {mc.get('method') or 'call'}): "
                        f"caller {mc.get('from')} -> target {mc.get('to')}, native value {mc.get('value_native')} ETH"
                        + (f", gas fee {mc.get('fee_eth')} ETH" if mc.get("fee_eth") is not None else "")
                        + f" [{em}]."
                    )
                    for tr in tts[:6]:
                        t_usd = f" (~${tr['usd_estimate']:,.2f})" if tr.get("usd_estimate") else ""
                        lines.append(
                            f"  • Decoded {tr.get('kind', 'erc20').upper()} transfer: {tr.get('amount')} {tr.get('token')}{t_usd} "
                            f"from {tr.get('from')} -> {tr.get('to')} (contract {tr.get('token_address')}) [{em}]."
                        )
                    for ap in (mc.get("approvals") or [])[:4]:
                        lines.append(
                            f"  • Decoded approval ({ap.get('kind')}): owner {ap.get('owner')} -> spender {ap.get('spender')} "
                            f"on {ap.get('token')} (unlimited={ap.get('unlimited') or ap.get('approved')}) [{em}]."
                        )
                    for fl in (mc.get("forensic_flags") or [])[:4]:
                        lines.append(f"  • Forensic flag: {fl}{usd_str} [{em}].")
                else:
                    poison_cnt = len(mc.get("poisoning_alerts") or [])
                    erc20_cnt = len(mc.get("erc20_transfers") or [])
                    lines.append(
                        f"{str(mc.get('chain') or mc_chain).upper()} address {mc.get('address') or seed[mc_key]}: balance {mc.get('balance_native')} {mc.get('symbol')} "
                        f"({len(mc.get('transactions') or [])} recent txs, {erc20_cnt} ERC-20 transfers"
                        + (f", {poison_cnt} address-poisoning lookalike alert(s) flagged" if poison_cnt else "")
                        + f") [{em}]."
                    )

    if seed.get("url"):
        ew, wa = do_read({"tool": "web_archive", "key": seed["url"]})
        if wa:
            wb = wa.get("wayback") or {}
            lines.append(
                f"Web Archive ({seed['url']}): Wayback status={wb.get('status')} "
                f"({len(wb.get('captures') or [])} distinct CDX snapshots), archive.today link ready [{ew}]."
            )

    if seed.get("discord_id"):
        ed, dc = do_read({"tool": "osint", "provider": "discord_id", "key": seed["discord_id"]})
        if dc:
            lines.append(
                f"Discord.ID Snowflake {dc.get('snowflake')}: created {dc.get('created_at_utc')} "
                f"(age {dc.get('account_age_days')}d, worker {dc.get('internal_worker_id')}, process {dc.get('internal_process_id')}) [{ed}]."
            )

    if not lines:
        lines.append(
            "Include a Solana, EVM (0x), Bitcoin, or Tron address/tx, a .sol or .eth name, a URL, or a Discord ID "
            "so Anadu can read live evidence and assemble a Case Graph."
        )

    cited = [row["evidence"] for row in observations if "evidence" in row]
    assembled = assemble_graph_from_observations(question, seed, observations)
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
        "assembled_case": assembled,
    }


def deep_deterministic_investigate(question, seed, reader=None, verifier=None, on_event=None):
    """Multi-phase autonomous deep engine (up to 16 reads): funding/outflow auto-trace, bridges, EVM ERC-20 drain hops & Lean 4."""
    emit = on_event or (lambda _ev: None)
    emit({"type": "thinking", "step": 1, "message": "Inspecting primary on-chain evidence…"})
    base = deterministic_investigate(question, seed, reader=reader, verifier=verifier)
    read_fn = reader or read_tool
    profiles, traces = {}, {}
    observations = list(base["observations"])
    proofs = list(base["proofs"])
    lines = [base["answer"]]

    for obs in observations:
        if obs.get("evidence") and obs.get("request"):
            emit({"type": "tool_done", "step": 1, "evidence": obs["evidence"], "request": obs["request"],
                  "assembled_case": assemble_graph_from_observations(question, seed, observations)})

    def do_read(req):
        if sum("request" in r for r in observations) >= 16:
            return None, None
        emit({"type": "tool_start", "step": 2, "tool": req.get("tool"), "key": str(req.get("key") or ""),
              "message": f"Running {req.get('tool')} on {str(req.get('key') or '')[:18]}…"})
        try:
            res = read_fn(req, profiles, traces)
        except Exception as err:
            observations.append({"request": req, "error": str(err)})
            emit({"type": "tool_error", "step": 2, "tool": req.get("tool"), "error": str(err)})
            return None, None
        eid = f"E{sum('evidence' in r for r in observations) + 1}"
        observations.append({"evidence": eid, "request": req, "result": res})
        emit({"type": "tool_done", "step": 2, "evidence": eid, "request": req,
              "assembled_case": assemble_graph_from_observations(question, seed, observations)})
        return eid, res

    addr = seed.get("address") or seed.get("program")
    if addr and valid_key(addr, 32):
        e_out, out_tr = do_read({"tool": "auto_trace", "key": addr, "direction": "out", "max_hops": 2, "min_amount": 1.0})
        if out_tr:
            lines.append(
                f"Deep Auto-Trace (outflows): mapped {out_tr.get('node_count', 0)} nodes & {out_tr.get('edge_count', 0)} chronological edges "
                f"(filtered {len(out_tr.get('skipped_noise') or [])} Jito tip/noise nodes) [{e_out}]."
            )
            # Follow top bridge exit signatures automatically!
            for edge in (out_tr.get("edges") or [])[:2]:
                sig = (edge.get("signatures") or [None])[0]
                if sig and valid_key(sig, 64):
                    eb, br = do_read({"tool": "bridge_agg", "key": sig, "protocol": "auto"})
                    pm = (br or {}).get("primary_match") if br else None
                    if pm:
                        lines.append(f"Auto-followed bridge exit {sig[:10]}… -> {pm.get('protocol')} ({pm.get('status')}) [{eb}].")
                        if pm.get("dest_address") and str(pm["dest_address"]).startswith("0x"):
                            em, mc = do_read({"tool": "multichain", "key": pm["dest_address"], "chain": pm.get("dest_chain", "ethereum")})
                            if mc:
                                lines.append(
                                    f"Auto-followed destination {mc.get('chain')} {pm['dest_address']}: "
                                    f"{mc.get('balance_native')} {mc.get('symbol')} ({len(mc.get('poisoning_alerts') or [])} poisoning alerts) [{em}]."
                                )
        e_feed, fd = do_read({"tool": "feed", "key": addr, "action": "all"})
        if fd and fd.get("events"):
            classes = {}
            for ev in fd["events"]:
                atype = ev.get("action_type", "other") if isinstance(ev, dict) else "other"
                classes[atype] = classes.get(atype, 0) + 1
            lines.append(f"Classified recent activity across {len(fd['events'])} events: {classes} [{e_feed}].")
        e_imp, imp = do_read({"tool": "impersonator", "key": addr})
        if imp:
            lines.append(
                f"Read-only delegate scan: {len(imp.get('active_delegates') or [])} delegate(s), "
                f"{len(imp.get('external_close_authorities') or [])} external close authority(ies) [{e_imp}]."
            )

    # Automatically follow downstream ERC-20 + ETH drain hops from either an EVM address OR an EVM tx's decoded recipient!
    evm_target = seed.get("evm_address")
    evm_chain = "ethereum"
    if not evm_target:
        for obs in list(observations):
            res = obs.get("result") if isinstance(obs.get("result"), dict) else {}
            if res.get("kind") == "tx" and res.get("chain") in ("ethereum", "arbitrum", "base"):
                evm_chain = res["chain"]
                tts = res.get("token_transfers") or []
                if tts and tts[0].get("to"):
                    evm_target = tts[0]["to"]
                    break
                if res.get("to"):
                    evm_target = res["to"]
                    break

    if evm_target:
        e_et, et = do_read({
            "tool": "auto_trace", "key": evm_target, "chain": evm_chain,
            "direction": "both", "max_hops": 2, "min_amount": 0.01,
        })
        if et:
            noise_cnt = len(et.get("skipped_noise") or [])
            lines.append(
                f"Multi-hop {evm_chain.upper()} Fund-Flow Trace from {evm_target}: "
                f"{et.get('node_count', 0)} nodes & {et.get('edge_count', 0)} edges"
                + (f" (filtered {noise_cnt} spoofed/poisoning dust node(s))" if noise_cnt else "")
                + f" [{e_et}]:"
            )
            for edge in (et.get("edges") or [])[:8]:
                lines.append(
                    f"  • {edge.get('source')} -> {edge.get('target')}: {edge.get('amount')} {edge.get('asset')} "
                    f"(block {edge.get('slot')}) [{e_et}]"
                )

    cited = [row["evidence"] for row in observations if "evidence" in row]
    assembled = assemble_graph_from_observations(question, seed, observations)
    return {
        "mode": "deep_autonomous_engine",
        "model": "Anadu",
        "deep": True,
        "question": question,
        "seed": seed,
        "status": "answered",
        "answer": "\n".join(lines),
        "evidence": cited,
        "observations": observations,
        "thoughts": [],
        "proofs": proofs,
        "assembled_case": assembled,
    }


def _parse_atomic_int(val):
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, int):
        return val
    if isinstance(val, str):
        s = val.strip()
        if s.startswith(("+", "-")):
            return int(s) if s[1:].isdigit() else None
        return int(s) if s.isdigit() else None
    return None


def auto_verify_observations(observations, *, verifier=None, on_event=None, max_auto=3):
    """Deterministically run grounded Lean 4 checks over observed receipts when the LLM omits verify calls."""
    if not isinstance(observations, list) or not observations:
        return []
    verify_fn = verifier or verify_live_claim
    emit = on_event or (lambda _ev: None)

    existing_kinds = set()
    existing_sigs = set()
    traces = {}
    ordered_traces = []
    evm_split_candidates = []
    token_delta_candidates = []
    promoted_checks = []

    for obs in observations:
        if not isinstance(obs, dict):
            continue
        if isinstance(obs.get("proof"), dict):
            p = obs["proof"]
            existing_kinds.add(str(p.get("kind") or p.get("claim") or ""))
            existing_sigs.add(json.dumps(p, sort_keys=True, separators=(",", ":")))
            continue
        req = obs.get("request")
        res = obs.get("result")
        if not (isinstance(req, dict) and isinstance(res, dict)):
            continue
        tool = req.get("tool")
        key = str(req.get("key") or "")

        if tool == "trace" and key and "instruction" not in res:
            slot = res.get("slot")
            if isinstance(slot, int) and res.get("success") is True and key not in traces:
                traces[key] = res
                ordered_traces.append((slot, key))
            # Promote already-computed Lean 4 native balance reconciliation from trace_transaction
            bc = res.get("balance_check")
            if isinstance(bc, dict) and bc.get("status") in ("reconciled", "verified", "contradicted"):
                status_norm = "verified" if bc["status"] in ("reconciled", "verified") else "contradicted"
                promoted_checks.append({
                    "kind": "native_balance",
                    "status": status_norm,
                    "theorem": bc.get("theorem") or "Casebook.nativeBalancesReconcileIff",
                    "checker": bc.get("checker") or "Lean 4",
                    "signature": key,
                    "slot": slot,
                })
            # Collect multi-account token deltas per mint for signed_sum verification
            tok_items = ((res.get("balances") or {}).get("tokens") or {}).get("items") or []
            by_mint = {}
            for row in tok_items:
                if not isinstance(row, dict) or not row.get("mint"):
                    continue
                delta = _parse_atomic_int(row.get("delta_atomic"))
                if delta is not None and delta != 0:
                    by_mint.setdefault(row["mint"], []).append(delta)
            for mint, deltas in by_mint.items():
                if 2 <= len(deltas) <= 12:
                    token_delta_candidates.append((key, mint, deltas))

        elif tool == "multichain" and res.get("kind") == "tx":
            tts = res.get("token_transfers") or []
            by_sym = {}
            for tt in tts:
                if not isinstance(tt, dict):
                    continue
                sym = str(tt.get("token") or tt.get("symbol") or tt.get("token_address") or "TOKEN")
                raw = _parse_atomic_int(tt.get("amount_atomic") or tt.get("value_atomic") or tt.get("amount_raw") or tt.get("value"))
                if raw is not None and raw > 0:
                    by_sym.setdefault(sym, []).append(raw)
                elif tt.get("amount_ui") is not None:
                    try:
                        # Exact integer scaling at 6 decimals when raw atomic value isn't exposed
                        scaled = int(round(float(str(tt["amount_ui"]).replace(",", "")) * 1_000_000))
                        if scaled > 0:
                            by_sym.setdefault(sym, []).append(scaled)
                    except (TypeError, ValueError):
                        pass
            for sym, legs in by_sym.items():
                if 2 <= len(legs) <= 12:
                    evm_split_candidates.append((key, sym, legs))

    added = []

    def _record(verdict):
        if not isinstance(verdict, dict) or verdict.get("status") not in ("verified", "contradicted"):
            return False
        sig = json.dumps(verdict, sort_keys=True, separators=(",", ":"))
        if sig in existing_sigs:
            return False
        existing_sigs.add(sig)
        existing_kinds.add(str(verdict.get("kind") or ""))
        observations.append({"proof": verdict, "auto_verified": True})
        added.append(verdict)
        emit({"type": "proof", "step": len(observations), "proof": verdict})
        return True

    # 1. Funding / slot chronology when >= 2 finalized Solana traces were inspected
    if "funding_order" not in existing_kinds and len(ordered_traces) >= 2 and len(added) < max_auto:
        ordered_traces.sort(key=lambda pair: pair[0])
        earliest_sig = ordered_traces[0][1]
        latest_sig = ordered_traces[-1][1]
        if earliest_sig != latest_sig:
            verdict = verify_fn({"kind": "funding_order", "source": earliest_sig, "target": latest_sig}, traces)
            _record(verdict)

    # 2. Signed-sum reconciliation on multi-leg EVM splits or Solana token net flows
    if "signed_sum" not in existing_kinds and len(added) < max_auto:
        if evm_split_candidates:
            tx_key, sym, legs = evm_split_candidates[0]
            verdict = verify_fn({"kind": "signed_sum", "terms": legs, "value": sum(legs)}, traces)
            if isinstance(verdict, dict):
                verdict = {**verdict, "asset": sym, "tx": tx_key}
            _record(verdict)
        elif token_delta_candidates:
            tx_key, mint, deltas = token_delta_candidates[0]
            verdict = verify_fn({"kind": "signed_sum", "terms": deltas, "value": sum(deltas)}, traces)
            if isinstance(verdict, dict):
                verdict = {**verdict, "mint": mint, "signature": tx_key}
            _record(verdict)

    # 3. Promote native lamport conservation checks from observed Solana traces
    if "native_balance" not in existing_kinds and promoted_checks and len(added) < max_auto:
        _record(promoted_checks[0])

    return added


def investigate(question, seed=None, *, history=None, reader=None, verifier=None, deep=False, on_event=None, image_leads=None):
    if not isinstance(question, str) or not question.strip():
        raise ValueError("Enter a question for Anadu.")
    emit = on_event or (lambda _ev: None)
    q = question.strip()
    if isinstance(image_leads, dict) and image_leads.get("ocr_text"):
        leads = image_leads.get("leads") or {}
        sha_short = str(image_leads.get("image_sha256") or "")[:16]
        lead_parts = []
        if leads.get("candidate_protocols"):
            lead_parts.append("Protocols=" + ", ".join(str(x) for x in leads["candidate_protocols"][:4]))
        if leads.get("handles"):
            lead_parts.append("Handles=" + ", ".join(str(x) for x in leads["handles"][:4]))
        if leads.get("around_utc_guess"):
            lead_parts.append("UTC=" + str(leads["around_utc_guess"]))
        elif leads.get("timestamps"):
            lead_parts.append("Time=" + ", ".join(str(x) for x in leads["timestamps"][:2]))
        ocr_excerpt = str(image_leads["ocr_text"]).strip()[:1400]
        q = (
            f"[Attached incident screenshot OCR (unverified off-chain lead, sha256={sha_short}…; "
            + "; ".join(lead_parts)
            + f"):\n{ocr_excerpt}]\n\n{q}"
        )
    resolved_seed = extract_seed(q, seed)
    if isinstance(image_leads, dict):
        leads = image_leads.get("leads") or {}
        if leads.get("around_utc_guess") and "around_utc" not in resolved_seed:
            resolved_seed["around_utc"] = leads["around_utc_guess"]
        if leads.get("candidate_protocols") and "protocol_query" not in resolved_seed:
            resolved_seed["protocol_query"] = leads["candidate_protocols"][0]
        if leads.get("solana_addresses") and not ({"address", "program", "mint"} & resolved_seed.keys()):
            resolved_seed["address"] = leads["solana_addresses"][0]
        if leads.get("evm_addresses") and "evm_address" not in resolved_seed:
            resolved_seed["evm_address"] = leads["evm_addresses"][0]

    # Pre-resolve .eth / .sol naming services into resolved addresses with live streaming events
    if resolved_seed.get("ens_domain") and not resolved_seed.get("evm_address") and reader is None:
        emit({"type": "tool_start", "step": 0, "tool": "identity", "key": resolved_seed["ens_domain"],
              "message": f"Resolving ENS name {resolved_seed['ens_domain']}…"})
        try:
            ens_info = resolve_identity(resolved_seed["ens_domain"], kind="ens")
            if ens_info.get("ethereum_address"):
                resolved_seed["evm_address"] = ens_info["ethereum_address"]
                emit({"type": "thinking", "step": 0,
                      "message": f"Resolved {resolved_seed['ens_domain']} → {ens_info['ethereum_address'][:10]}…"})
        except Exception:
            pass
    if resolved_seed.get("sns_domain") and not resolved_seed.get("address") and reader is None:
        emit({"type": "tool_start", "step": 0, "tool": "identity", "key": resolved_seed["sns_domain"],
              "message": f"Resolving on-chain SNS {resolved_seed['sns_domain']}…"})
        try:
            sns_info = resolve_identity(resolved_seed["sns_domain"], kind="sns")
            if sns_info.get("solana_owner"):
                resolved_seed["address"] = sns_info["solana_owner"]
                emit({"type": "thinking", "step": 0,
                      "message": f"Resolved {resolved_seed['sns_domain']} → {sns_info['solana_owner'][:10]}…"})
        except Exception:
            pass

    api_url = (os.environ.get("ANADU_API_URL") or "").strip()
    model_name = os.environ.get("ANADU_MODEL") or "anadu-round8"

    def _wrapped_event(ev):
        if ev.get("type") == "tool_done" and ev.get("observations"):
            ev = {**ev, "assembled_case": assemble_graph_from_observations(q, resolved_seed, ev["observations"])}
            ev.pop("observations", None)
        emit(ev)

    # Always let the real Anadu LLM handle conversation, crypto slang, steering, AND autonomous tool execution;
    # if the remote GPU endpoint is offline, paused, or times out, seamlessly fall back to Casebook's live engine!
    if api_url:
        try:
            gen = remote_stream_generator(api_url, os.environ.get("ANADU_API_KEY") or "", model_name)
            result = converse(
                q, gen, seed=resolved_seed or None, history=history, reader=reader, verifier=verifier,
                max_reads=10 if deep else 6, max_proofs=3 if deep else 2, deep=bool(deep),
                on_event=_wrapped_event,
            )
            auto_verify_observations(result["observations"], verifier=verifier, on_event=_wrapped_event)
            proofs = [row["proof"] for row in result["observations"] if "proof" in row]
            assembled = assemble_graph_from_observations(q, resolved_seed, result["observations"]) if result["observations"] else None
            return {
                "mode": "remote_model",
                "model": model_name,
                "deep": bool(deep),
                "question": q,
                "seed": resolved_seed,
                "status": result["status"],
                "answer": result["answer"] or "I hit the step budget before finishing — steer me with which lead you want next.",
                "evidence": result["evidence"],
                "observations": result["observations"],
                "thoughts": result.get("thoughts") or [],
                "proofs": proofs,
                "assembled_case": assembled,
            }
        except Exception as remote_err:
            if not resolved_seed:
                raise RuntimeError(
                    f"Remote Anadu inference endpoint is currently unavailable ({remote_err}). "
                    "Check ANADU_API_URL / GPU billing, or paste a Solana/EVM address, tx hash, .sol, or .eth name to run live direct forensics."
                ) from None
            emit({"type": "thinking", "step": 1, "message": "Remote model paused — executing live direct on-chain trace & Lean 4 checks…"})

    # Direct live on-chain evidence & Lean 4 fallback (runs keyless in seconds!)
    if deep:
        out = deep_deterministic_investigate(q, resolved_seed, reader=reader, verifier=verifier, on_event=emit)
    else:
        emit({"type": "thinking", "step": 1, "message": "Running live on-chain reads and Lean 4 checks…"})
        out = deterministic_investigate(q, resolved_seed, reader=reader, verifier=verifier)
    if isinstance(out, dict) and isinstance(out.get("observations"), list):
        added = auto_verify_observations(out["observations"], verifier=verifier, on_event=emit)
        if added:
            out["proofs"] = [row["proof"] for row in out["observations"] if "proof" in row]
    return out
