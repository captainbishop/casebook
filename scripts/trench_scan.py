"""Solana Trench Mode: Pump.fun / PumpSwap team-wallet bundling, serial rugger, and mint trap scanner.

Designed for both everyday Solana traders ("check this CA before I buy / track the rugger") and formal
forensic investigators. Separates cryptographic on-chain facts and Lean 4 verified sums from behavioral
bundling leads.
"""

import argparse
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
import json
import time

from attribution import detect_cex_freeze_targets, lookup_entity_fast
from evidence import recent_funding, rpc, valid_key
from graph_engine import JITO_TIP_ACCOUNTS
from portfolio import coingecko_token_intel
from verification import check_claims

try:
    from solders.pubkey import Pubkey
except Exception:  # pragma: no cover
    Pubkey = None


PUMPFUN_PROGRAM = "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P"
PUMPSWAP_AMM = "pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA"
RAYDIUM_V4 = "675kPX9MHTjS2zt1qfr1NYHuzeLXfQM9H24wFSUt1Mp8"
TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022_PROGRAM = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"

_SYSTEM_IGNORE = {
    PUMPFUN_PROGRAM,
    PUMPSWAP_AMM,
    RAYDIUM_V4,
    TOKEN_PROGRAM,
    TOKEN_2022_PROGRAM,
    "11111111111111111111111111111111",
    "ComputeBudget111111111111111111111111111111",
    "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL",
    "CebN5WGQ4jvEPvsVU4EoHEpgzq1VV7AbicfhtW4xC9iM",
    *JITO_TIP_ACCOUNTS,
}


def derive_pumpfun_bonding_curve(mint):
    """Deterministically derive the Pump.fun bonding-curve PDA for a Solana mint."""
    if Pubkey is None or not valid_key(mint, 32):
        return None
    try:
        pda, _ = Pubkey.find_program_address(
            [b"bonding-curve", bytes(Pubkey.from_string(mint))],
            Pubkey.from_string(PUMPFUN_PROGRAM),
        )
        return str(pda)
    except Exception:
        return None


def _account_keys(tx_obj):
    msg = (tx_obj.get("transaction") or {}).get("message") or {}
    raw = msg.get("accountKeys") or []
    keys = []
    for k in raw:
        keys.append(k.get("pubkey") if isinstance(k, dict) else str(k))
    loaded = (tx_obj.get("meta") or {}).get("loadedAddresses") or {}
    for k in (loaded.get("writable") or []) + (loaded.get("readonly") or []):
        keys.append(str(k))
    return keys


def _mint_deltas_from_tx(tx_obj, mint):
    """Compute exact atomic token delta per owner wallet for `mint`, plus SOL delta and Jito tip flag."""
    meta = tx_obj.get("meta") or {}
    keys = _account_keys(tx_obj)
    fee_payer = keys[0] if keys else None

    pre_tok = defaultdict(int)
    post_tok = defaultdict(int)
    for b in meta.get("preTokenBalances") or []:
        if b.get("mint") == mint and b.get("owner"):
            pre_tok[b["owner"]] += int((b.get("uiTokenAmount") or {}).get("amount") or 0)
    for b in meta.get("postTokenBalances") or []:
        if b.get("mint") == mint and b.get("owner"):
            post_tok[b["owner"]] += int((b.get("uiTokenAmount") or {}).get("amount") or 0)

    token_deltas = {}
    for owner in set(pre_tok) | set(post_tok):
        d = post_tok[owner] - pre_tok[owner]
        if d != 0:
            token_deltas[owner] = d

    pre_sol = meta.get("preBalances") or []
    post_sol = meta.get("postBalances") or []
    sol_deltas = {}
    jito_tipped = False
    for idx, addr in enumerate(keys):
        if idx < len(pre_sol) and idx < len(post_sol):
            ds = int(post_sol[idx]) - int(pre_sol[idx])
            if ds != 0:
                sol_deltas[addr] = ds
            if addr in JITO_TIP_ACCOUNTS and ds > 0:
                jito_tipped = True

    invoked = set()
    msg = (tx_obj.get("transaction") or {}).get("message") or {}
    for ix in msg.get("instructions") or []:
        pid = ix.get("programId")
        if pid:
            invoked.add(pid)
    for grp in meta.get("innerInstructions") or []:
        for ix in grp.get("instructions") or []:
            pid = ix.get("programId")
            if pid:
                invoked.add(pid)

    return {
        "fee_payer": fee_payer,
        "token_deltas": token_deltas,
        "sol_deltas": sol_deltas,
        "jito_tipped": jito_tipped,
        "invoked_programs": invoked,
    }


def _pct(part, total):
    if not total or total <= 0:
        return 0.0
    return round(float((Decimal(part) * Decimal(100)) / Decimal(total)), 2)


def trench_scan_mint(mint, *, rpc_fn=None, funding_fn=None, verify_lean=True,
                     max_early_txs=25, max_sig_pages=6, time_budget_s=18.0):
    """Analyze a Solana token mint for Pump.fun/PumpSwap team-wallet bundling, serial rugger signals, and traps."""
    mint_str = str(mint or "").strip()
    if not valid_key(mint_str, 32):
        raise ValueError("Enter a valid 32-byte Solana token mint address (CA).")

    call_rpc = rpc_fn or rpc
    fund_lookup = funding_fn or (lambda a: recent_funding(a, depth=1))
    deadline = time.monotonic() + max(4.0, float(time_budget_s or 18.0))

    # 1. Mint account & Token-2022 trap inspection
    acct_resp = call_rpc("getAccountInfo", [mint_str, {"encoding": "jsonParsed", "commitment": "finalized"}])
    ctx_slot = (acct_resp.get("context") or {}).get("slot")
    acct = acct_resp.get("value")
    if not acct:
        raise LookupError(f"Mint account {mint_str} not found on Solana mainnet.")
    owner_prog = acct.get("owner") or ""
    parsed_data = acct.get("data") if isinstance(acct.get("data"), dict) else {}
    parsed = parsed_data.get("parsed") if isinstance(parsed_data, dict) else None
    if owner_prog not in (TOKEN_PROGRAM, TOKEN_2022_PROGRAM) or not isinstance(parsed, dict) or parsed.get("type") != "mint":
        raise ValueError("Address is not a finalized SPL or Token-2022 mint.")
    info = parsed.get("info") or {}
    decimals = int(info.get("decimals") or 0)
    supply_atomic = int(info.get("supply") or 0)
    mint_authority = info.get("mintAuthority")
    freeze_authority = info.get("freezeAuthority")
    extensions = info.get("extensions") or []
    risky_extensions = []
    for ext in extensions:
        ename = ext.get("extension") if isinstance(ext, dict) else str(ext)
        if ename in ("transferHook", "transferFeeConfig", "permanentDelegate", "defaultAccountState", "nonTransferable"):
            risky_extensions.append(ename)

    # 2. Pump.fun bonding-curve PDA probe + top holder concentration
    bonding_curve = derive_pumpfun_bonding_curve(mint_str)
    is_pumpfun = mint_str.lower().endswith("pump")
    curve_exists = False
    if bonding_curve:
        try:
            bc_resp = call_rpc("getAccountInfo", [bonding_curve, {"encoding": "base64", "commitment": "finalized"}])
            bc_val = bc_resp.get("value")
            if isinstance(bc_val, dict) and bc_val.get("owner") == PUMPFUN_PROGRAM:
                curve_exists = True
                is_pumpfun = True
        except Exception:
            pass

    top_holders = []
    top10_non_curve_atomic = 0
    try:
        lg = call_rpc("getTokenLargestAccounts", [mint_str, {"commitment": "finalized"}])
        for item in (lg.get("value") or [])[:12]:
            amt = int(item.get("amount") or 0)
            ta = item.get("address") or ""
            pct = _pct(amt, supply_atomic)
            top_holders.append({
                "token_account": ta,
                "amount_atomic": str(amt),
                "amount_ui": item.get("uiAmountString") or str(amt),
                "supply_pct": pct,
            })
        # Exclude the single largest account if it looks like the bonding curve / AMM pool (>30% on active curve)
        counted = 0
        for idx_h, h in enumerate(top_holders):
            if idx_h == 0 and curve_exists and h["supply_pct"] >= 25.0:
                continue
            top10_non_curve_atomic += int(h["amount_atomic"])
            counted += 1
            if counted >= 10:
                break
    except Exception:
        pass

    # 3. Walk signatures backward on bonding curve (if Pump.fun) or mint to find creation slot + early buyers
    scan_target = bonding_curve if curve_exists and bonding_curve else mint_str
    all_sigs = []
    before = None
    pages_scanned = 0
    reached_genesis = False
    for _ in range(max_sig_pages):
        if time.monotonic() >= deadline - 6.0 and all_sigs:
            break
        opts = {"commitment": "finalized", "limit": 100}
        if before:
            opts["before"] = before
        batch = call_rpc("getSignaturesForAddress", [scan_target, opts])
        pages_scanned += 1
        if not isinstance(batch, list) or not batch:
            reached_genesis = True
            break
        all_sigs.extend(batch)
        before = batch[-1].get("signature")
        if len(batch) < 100:
            reached_genesis = True
            break

    # Earliest finalized non-error signatures (preserve Solana's reverse-chronological intra-slot order)
    valid_sigs = [s for s in reversed(all_sigs) if s.get("err") is None and isinstance(s.get("slot"), int)]
    valid_sigs.sort(key=lambda s: s["slot"])

    creation_slot = valid_sigs[0]["slot"] if valid_sigs else None
    creation_sig = valid_sigs[0]["signature"] if valid_sigs else None
    creation_bt = valid_sigs[0].get("blockTime") if valid_sigs else None
    creation_utc = datetime.fromtimestamp(creation_bt, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if isinstance(creation_bt, int) else None

    early_sigs = [
        s for s in valid_sigs
        if creation_slot is not None and s["slot"] <= creation_slot + 5
    ][:max_early_txs]

    # 4. Decode early launch window transactions (slot 0 + first 5 slots)
    deployer = None
    venue = "Pump.fun" if is_pumpfun else "Solana SPL"
    buyers = {}  # wallet -> stats
    slot_counts = defaultdict(int)
    jito_early_txs = 0
    early_edges = []

    for s_item in early_sigs:
        if time.monotonic() >= deadline - 3.5:
            break
        sig = s_item["signature"]
        slot = s_item["slot"]
        try:
            tx = call_rpc("getTransaction", [sig, {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 0, "commitment": "finalized"}])
        except Exception:
            continue
        if not isinstance(tx, dict):
            continue
        parsed_tx = _mint_deltas_from_tx(tx, mint_str)
        if PUMPFUN_PROGRAM in parsed_tx["invoked_programs"]:
            is_pumpfun = True
            venue = "Pump.fun"
        elif PUMPSWAP_AMM in parsed_tx["invoked_programs"] and venue != "Pump.fun":
            venue = "PumpSwap"
        elif RAYDIUM_V4 in parsed_tx["invoked_programs"] and venue == "Solana SPL":
            venue = "Raydium"

        if sig == creation_sig and parsed_tx["fee_payer"]:
            deployer = parsed_tx["fee_payer"]
        if parsed_tx["jito_tipped"]:
            jito_early_txs += 1

        slot_counts[slot] += 1
        bt = tx.get("blockTime")
        ts_utc = datetime.fromtimestamp(bt, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if isinstance(bt, int) else ""

        for owner, tok_delta in parsed_tx["token_deltas"].items():
            if owner in _SYSTEM_IGNORE or owner == bonding_curve:
                continue
            if tok_delta <= 0:
                continue
            sol_spent = max(0, -parsed_tx["sol_deltas"].get(owner, 0))
            rec = buyers.setdefault(owner, {
                "wallet": owner,
                "tokens_atomic": 0,
                "sol_spent_lamports": 0,
                "first_slot": slot,
                "slot_offset": (slot - creation_slot) if creation_slot is not None else 0,
                "jito_tipped": False,
                "fee_payers": set(),
                "signatures": [],
                "is_deployer": owner == deployer,
            })
            rec["tokens_atomic"] += tok_delta
            rec["sol_spent_lamports"] += sol_spent
            rec["first_slot"] = min(rec["first_slot"], slot)
            rec["slot_offset"] = (rec["first_slot"] - creation_slot) if creation_slot is not None else 0
            rec["jito_tipped"] = rec["jito_tipped"] or parsed_tx["jito_tipped"]
            if parsed_tx["fee_payer"] and parsed_tx["fee_payer"] != owner:
                rec["fee_payers"].add(parsed_tx["fee_payer"])
            if sig not in rec["signatures"]:
                rec["signatures"].append(sig)
            if owner == deployer:
                rec["is_deployer"] = True
            early_edges.append({
                "source": owner,
                "destination": bonding_curve or mint_str,
                "amount": round(sol_spent / 1e9, 4),
                "asset": "SOL",
                "chain": "solana",
                "tx_hash": sig,
                "timestamp": ts_utc,
            })

    # 5. Identify slot-0 / bundled team wallets & shared SOL funders
    slot0_buyers = [b for b in buyers.values() if b["slot_offset"] == 0]
    early_buyer_list = sorted(buyers.values(), key=lambda b: (b["slot_offset"], -b["tokens_atomic"]))

    # Probe 1-hop SOL funders for deployer + top bundled buyers (strictly time-bounded)
    funder_map = {}  # wallet -> set of funders
    cex_funding_hits = []
    wallets_to_fund_check = []
    if deployer:
        wallets_to_fund_check.append(deployer)
    for b in early_buyer_list[:6]:
        if b["wallet"] not in wallets_to_fund_check:
            wallets_to_fund_check.append(b["wallet"])

    for w in wallets_to_fund_check:
        if time.monotonic() >= deadline - 1.2:
            break
        try:
            fres = fund_lookup(w)
            edges = fres.get("edges") or []
            f_set = set()
            for e in edges:
                src = e.get("source")
                if src and src != w and src not in _SYSTEM_IGNORE:
                    f_set.add(src)
                    ent = lookup_entity_fast(src, include_custom=False)
                    if ent and ent.get("kind") == "cex":
                        cex_funding_hits.append({
                            "wallet": w,
                            "is_deployer": w == deployer,
                            "funder": src,
                            "exchange": ent["entity"],
                            "role": ent["role"],
                            "signature": e.get("signature"),
                        })
            funder_map[w] = f_set
        except Exception:
            funder_map[w] = set()

    # Group wallets sharing a non-CEX SOL funder (strong team-bundle signal!)
    funder_groups = defaultdict(list)
    for w, fset in funder_map.items():
        for f in fset:
            ent = lookup_entity_fast(f, include_custom=False)
            if ent and ent.get("kind") in ("cex", "program"):
                continue
            funder_groups[f].append(w)
    shared_funder_rings = [
        {"funder": f, "funded_wallets": sorted(set(ws)), "count": len(set(ws))}
        for f, ws in funder_groups.items()
        if len(set(ws)) >= 2
    ]

    # Mark bundled team wallets: slot-0 buyers (excluding organic post-slot buyers unless funded by deployer/shared ring)
    ring_wallets = {w for ring in shared_funder_rings for w in ring["funded_wallets"]}
    deployer_funded = {w for w, fset in funder_map.items() if deployer and deployer in fset}
    bundled_wallets = []
    for b in early_buyer_list:
        reasons = []
        if b["is_deployer"]:
            reasons.append("deployer_self_buy")
        if b["slot_offset"] == 0:
            reasons.append("slot_0_bundle" if (len(slot0_buyers) >= 2 or b["jito_tipped"]) else "slot_0_buy")
        if b["wallet"] in deployer_funded:
            reasons.append("funded_by_deployer")
        if b["wallet"] in ring_wallets:
            reasons.append("shared_sol_funder_ring")
        if b["fee_payers"]:
            reasons.append("external_fee_payer_sponsor")
        if reasons:
            bundled_wallets.append({
                "wallet": b["wallet"],
                "tokens_atomic": str(b["tokens_atomic"]),
                "supply_pct": _pct(b["tokens_atomic"], supply_atomic),
                "sol_spent": round(b["sol_spent_lamports"] / 1e9, 4),
                "first_slot": b["first_slot"],
                "slot_offset": b["slot_offset"],
                "jito_tipped": b["jito_tipped"],
                "is_deployer": b["is_deployer"],
                "reasons": reasons,
                "signatures": b["signatures"][:3],
            })

    bundled_atomic_total = sum(int(w["tokens_atomic"]) for w in bundled_wallets)
    bundled_supply_pct = _pct(bundled_atomic_total, supply_atomic)

    # Lean 4 formal verification of bundled token sum
    lean_bundle_proof = None
    if verify_lean and bundled_wallets:
        try:
            terms = [int(w["tokens_atomic"]) for w in bundled_wallets]
            checked = check_claims([{"kind": "sum", "terms": terms, "value": bundled_atomic_total}])
            lean_bundle_proof = checked[0] if checked else {"status": "unavailable"}
        except Exception:
            lean_bundle_proof = {"status": "unavailable"}

    # 6. Deployer serial-launcher / CEX cashout check (bounded)
    deployer_prior_tx_count = 0
    deployer_cex_hits = []
    if deployer and time.monotonic() < deadline - 0.8:
        try:
            d_sigs = call_rpc("getSignaturesForAddress", [deployer, {"commitment": "finalized", "limit": 40}])
            if isinstance(d_sigs, list):
                deployer_prior_tx_count = len(d_sigs)
        except Exception:
            pass
    for hit in cex_funding_hits:
        if hit["is_deployer"]:
            deployer_cex_hits.append(hit)

    # 7. Risk scoring & plain-English Trench Verdict
    score = 0
    red_flags = []
    if mint_authority:
        score += 25
        red_flags.append(f"Mint authority is STILL ACTIVE ({mint_authority[:8]}…) — dev can mint infinite tokens.")
    if freeze_authority:
        score += 25
        red_flags.append(f"Freeze authority is STILL ACTIVE ({freeze_authority[:8]}…) — dev can freeze your wallet from selling.")
    if risky_extensions:
        score += 20
        red_flags.append(f"Token-2022 risky extensions detected: {', '.join(risky_extensions)}.")
    if len(slot0_buyers) >= 2:
        score += min(35, 15 + len(slot0_buyers) * 4)
        red_flags.append(
            f"Slot-0 bundle detected: {len(slot0_buyers)} wallets bought in the exact creation slot ({creation_slot})"
            + (f" ({jito_early_txs} Jito-tipped txs)." if jito_early_txs else ".")
        )
    if bundled_supply_pct >= 15.0:
        score += 25
        red_flags.append(f"Bundled / team-linked early wallets captured {bundled_supply_pct:.2f}% of total supply.")
    elif bundled_supply_pct >= 5.0:
        score += 12
        red_flags.append(f"Early slot-0 / linked wallets captured {bundled_supply_pct:.2f}% of total supply.")
    if shared_funder_rings:
        score += 25
        ring0 = shared_funder_rings[0]
        red_flags.append(
            f"Shared SOL funder ring: {ring0['funder'][:8]}… funded {ring0['count']} wallets in the launch cohort (strong team-bundle signal)."
        )
    if deployer_funded:
        score += 20
        red_flags.append(f"Deployer directly funded {len(deployer_funded)} early buyer wallet(s).")

    score = min(100, score)
    if score >= 65:
        risk_level = "CRITICAL"
    elif score >= 40:
        risk_level = "HIGH"
    elif score >= 18:
        risk_level = "MODERATE"
    else:
        risk_level = "LOW_SIGNAL"

    if red_flags:
        plain_summary = f"{venue} launch flagged {risk_level} ({score}/100): " + " ".join(red_flags[:2])
    else:
        plain_summary = (
            f"{venue} launch shows LOW_SIGNAL ({score}/100) across the scanned window "
            f"({len(early_sigs)} early txs, mint/freeze authorities renounced)."
        )

    # 8. Build ready-to-render Live Flow Canvas graph
    nodes = [{
        "id": mint_str,
        "label": f"Mint {mint_str[:6]}…{mint_str[-4:]}",
        "chain": "solana",
        "category": "protocol",
        "x": 420,
        "y": 140,
        "note": f"{venue} · Risk {risk_level} ({score}/100) · Bundled {bundled_supply_pct}%",
    }]
    edges = []
    seen_nodes = {mint_str}
    if deployer and deployer not in seen_nodes:
        seen_nodes.add(deployer)
        nodes.append({
            "id": deployer,
            "label": f"Deployer {deployer[:6]}…",
            "chain": "solana",
            "category": "attacker" if score >= 40 else "wallet",
            "x": 120,
            "y": 60,
            "note": f"Creation tx {creation_sig[:10]}…" if creation_sig else "Token deployer",
        })
        edges.append({
            "id": "tr-deploy",
            "source": deployer,
            "target": mint_str,
            "asset": "DEPLOY",
            "chain": "solana",
            "amount": 1,
            "tx_count": 1,
            "label": f"Created @ slot {creation_slot}",
            "signatures": [creation_sig] if creation_sig else [],
        })
    for idx_r, ring in enumerate(shared_funder_rings[:3]):
        fid = ring["funder"]
        if fid not in seen_nodes:
            seen_nodes.add(fid)
            nodes.append({
                "id": fid,
                "label": f"Funder {fid[:6]}…",
                "chain": "solana",
                "category": "funder",
                "x": 60,
                "y": 220 + idx_r * 110,
                "note": f"Funded {ring['count']} launch wallets",
            })
        for fw in ring["funded_wallets"]:
            edges.append({
                "id": f"tr-fund-{idx_r}-{fw[:6]}",
                "source": fid,
                "target": fw,
                "asset": "SOL",
                "chain": "solana",
                "amount": 1,
                "tx_count": 1,
                "label": "Funded SOL",
                "signatures": [],
            })
    for idx_b, bw in enumerate(bundled_wallets[:8]):
        wid = bw["wallet"]
        if wid not in seen_nodes:
            seen_nodes.add(wid)
            nodes.append({
                "id": wid,
                "label": f"Bundle #{idx_b + 1} ({bw['supply_pct']}%)",
                "chain": "solana",
                "category": "attacker" if ("slot_0_bundle" in bw["reasons"] or "shared_sol_funder_ring" in bw["reasons"]) else "wallet",
                "x": 720,
                "y": 40 + idx_b * 96,
                "note": ", ".join(bw["reasons"]),
            })
        edges.append({
            "id": f"tr-buy-{idx_b}",
            "source": mint_str,
            "target": wid,
            "asset": f"{bw['supply_pct']}% supply",
            "chain": "solana",
            "amount": bw["supply_pct"],
            "tx_count": len(bw["signatures"]),
            "label": f"Slot +{bw['slot_offset']} · {bw['sol_spent']} SOL",
            "signatures": bw["signatures"],
        })

    cex_targets = detect_cex_freeze_targets(early_edges)

    # 8. Live CoinGecko Onchain market, FDV & DEX pool liquidity check (best-effort within budget)
    cg_market = None
    if rpc_fn is None and time.monotonic() < deadline - 1.0:
        try:
            cg_market = coingecko_token_intel(mint_str)
            if cg_market.get("status") == "ok":
                for mf in cg_market.get("market_risk_flags") or []:
                    if mf not in red_flags:
                        red_flags.append(mf)
        except Exception:
            cg_market = None

    return {
        "mint": mint_str,
        "venue": venue,
        "observed_slot": ctx_slot,
        "coingecko_market": cg_market,
        "bonding_curve": bonding_curve if curve_exists else None,
        "token_program": "Token-2022" if owner_prog == TOKEN_2022_PROGRAM else "SPL Token",
        "decimals": decimals,
        "supply_atomic": str(supply_atomic),
        "safety": {
            "mint_authority": mint_authority,
            "freeze_authority": freeze_authority,
            "risky_token2022_extensions": risky_extensions,
            "top10_non_curve_supply_pct": _pct(top10_non_curve_atomic, supply_atomic),
        },
        "launch": {
            "creation_slot": creation_slot,
            "creation_signature": creation_sig,
            "creation_time_utc": creation_utc,
            "deployer": deployer,
            "deployer_recent_tx_count": deployer_prior_tx_count,
            "reached_genesis": reached_genesis,
            "pages_scanned": pages_scanned,
            "early_txs_decoded": len(early_sigs),
            "jito_tipped_early_txs": jito_early_txs,
        },
        "bundling": {
            "slot_0_buyer_count": len(slot0_buyers),
            "bundled_wallet_count": len(bundled_wallets),
            "bundled_tokens_atomic": str(bundled_atomic_total),
            "bundled_supply_pct": bundled_supply_pct,
            "shared_funder_rings": shared_funder_rings,
            "deployer_funded_buyers": sorted(deployer_funded),
            "bundled_wallets": bundled_wallets[:15],
            "lean_sum_proof": lean_bundle_proof,
        },
        "cex_links": {
            "funding_sources": cex_funding_hits,
            "deployer_cex_funding": deployer_cex_hits,
            "freeze_targets": cex_targets,
        },
        "top_holders": top_holders[:10],
        "verdict": {
            "risk_level": risk_level,
            "risk_score": score,
            "red_flags": red_flags,
            "plain_summary": plain_summary,
        },
        "graph": {"nodes": nodes, "edges": edges, "memos": []},
        "evidence_note": (
            "Mint authorities, slot-0 token deltas, and bundled token sums (Lean 4) are finalized on-chain facts; "
            "shared-funder rings and Jito-tipped same-slot buys are high-confidence behavioral bundling leads."
        ),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mint", help="Solana token mint address (CA)")
    args = parser.parse_args()
    try:
        print(json.dumps(trench_scan_mint(args.mint), indent=2))
    except (OSError, ValueError, RuntimeError, LookupError) as err:
        parser.exit(1, f"{err}\n")
