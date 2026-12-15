"""Wallet clustering & common-control heuristic engine for Solana investigations.

Surfaces and scores 5 distinct link classes with explicit evidentiary tiers so analysts and Anadu never
conflate shared public infrastructure or fee sponsorship with cryptographic common control:
1. shared_upgrade_authority  (cryptographic_proof, 1.00)
2. shared_sol_funder         (strong_lead, 0.75)
3. shared_fee_payer          (moderate_lead, 0.45)
4. same_slot_or_jito_cohort  (timing_lead, 0.35)
5. shared_counterparty       (context_overlap, 0.30; public bridges/DEXs excluded from clustering)
"""

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import json
import time

from evidence import recent_funding, valid_key
from graph_engine import BRIDGE_EXIT_PROGRAMS, JITO_TIP_ACCOUNTS
from programs import inspect_program
from solana_trace import trace_transaction
from wallet import wallet_history


PUBLIC_INFRASTRUCTURE = {
    *JITO_TIP_ACCOUNTS,
    *BRIDGE_EXIT_PROGRAMS.keys(),
    "7uTT8Xi5RWXzy7h9XL244GRgEycDYDhLjr3ZyNdXi8pZ",  # Relay Depository SOL Vault
    "11111111111111111111111111111111",
    "ComputeBudget111111111111111111111111111111",
    "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
    "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb",
    "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL",
    "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4",
    "whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc",
    "LBUZKhRxPF3XUpBCjp4YzTKgLccjZhTSDM9YuVaPwxo",
}


class _UnionFind:
    def __init__(self, items):
        self.parent = {x: x for x in items}

    def find(self, x):
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def analyze_cluster(addresses, *, min_confidence=0.45, max_peers=8, time_budget_s=14.0,
                    history_fn=None, program_fn=None, funding_fn=None, trace_fn=None):
    """Cluster a seed Solana address or cohort of addresses with explicit proof vs lead tiers."""
    if isinstance(addresses, str):
        raw_list = [a.strip() for a in addresses.split(",") if a.strip()]
    else:
        raw_list = [str(a).strip() for a in (addresses or []) if str(a).strip()]
    if not raw_list:
        raise ValueError("Provide at least one 32-byte Solana address to cluster.")
    subjects = []
    for addr in raw_list:
        if not valid_key(addr, 32):
            raise ValueError(f"Invalid Solana address for clustering: {addr}")
        if addr not in subjects:
            subjects.append(addr)
    if len(subjects) > 12:
        raise ValueError("Cluster analysis supports up to 12 seed addresses per request.")

    hist = history_fn or wallet_history
    prog_inspect = program_fn or (lambda p: inspect_program(p, source_lookup=None))
    fund_lookup = funding_fn or (lambda a: recent_funding(a, depth=1))
    tracer = trace_fn or trace_transaction

    # If only 1 seed address was provided, automatically gather its top non-infra transfer peers to form a cohort
    histories = {}
    expanded_from_seed = False
    if len(subjects) == 1:
        expanded_from_seed = True
        seed = subjects[0]
        try:
            page = hist(seed)
            histories[seed] = page.get("events") or []
        except Exception:
            histories[seed] = []
        peer_counts = defaultdict(int)
        for ev in histories[seed]:
            for tr in ev.get("transfers") or []:
                for role in ("source_owner", "source", "destination_owner", "destination"):
                    p = tr.get(role)
                    if p and p != seed and valid_key(p, 32) and p not in PUBLIC_INFRASTRUCTURE:
                        peer_counts[p] += 1
        for peer, _ in sorted(peer_counts.items(), key=lambda kv: -kv[1])[:min(max_peers, 6)]:
            subjects.append(peer)

    # Fetch bounded history, funding, and program authority metadata for each subject within time budget
    deadline = time.monotonic() + max(2.0, float(time_budget_s or 14.0))
    partial = False
    scanned_subjects = 0
    funders_by_subject = {}
    fee_payers_by_subject = defaultdict(set)
    slots_by_subject = defaultdict(set)
    jito_slots_by_subject = defaultdict(set)
    counterparties_by_subject = defaultdict(set)
    authority_of = {}  # program -> upgrade_authority
    direct_edges = []

    for idx_s, addr in enumerate(subjects):
        if idx_s > 0 and time.monotonic() >= deadline:
            partial = True
            break
        scanned_subjects += 1
        # Check first if address is an executable program with an on-chain upgrade authority
        is_executable = False
        try:
            prof = prog_inspect(addr)
            dep = prof.get("deployment") or {}
            if dep.get("loader"):
                is_executable = True
            auth = dep.get("upgrade_authority")
            if auth and valid_key(auth, 32):
                authority_of[addr] = auth
        except Exception:
            pass

        # Executable programs can have millions of user transactions; skip wallet-history/SOL-funding scans on programs
        if is_executable:
            histories[addr] = []
            funders_by_subject[addr] = set()
            continue

        if addr not in histories:
            if time.monotonic() >= deadline:
                partial = True
                break
            try:
                histories[addr] = (hist(addr) or {}).get("events") or []
            except Exception:
                histories[addr] = []

        # Inbound SOL funders (1-hop, run for non-executable wallets)
        if time.monotonic() < deadline:
            try:
                fres = fund_lookup(addr)
                edges = fres.get("edges") or []
                funders_by_subject[addr] = {
                    e["source"] for e in edges
                    if e.get("destination") == addr and e.get("source") and e["source"] not in PUBLIC_INFRASTRUCTURE
                }
            except Exception:
                funders_by_subject[addr] = set()
        else:
            funders_by_subject[addr] = set()
            partial = True

        # Scan loaded events for fee payers, slots, Jito tips, and counterparties
        for ev in histories[addr][:15]:
            slot = ev.get("slot")
            if isinstance(slot, int):
                slots_by_subject[addr].add(slot)
            sig = ev.get("signature")
            for tr in ev.get("transfers") or []:
                src = tr.get("source_owner") or tr.get("source")
                dst = tr.get("destination_owner") or tr.get("destination")
                if dst in JITO_TIP_ACCOUNTS and isinstance(slot, int):
                    jito_slots_by_subject[addr].add(slot)
                if src == addr and dst and dst != addr:
                    counterparties_by_subject[addr].add(dst)
                elif dst == addr and src and src != addr:
                    counterparties_by_subject[addr].add(src)
                    if tr.get("asset") == "SOL" and src not in PUBLIC_INFRASTRUCTURE:
                        funders_by_subject[addr].add(src)
            if ev.get("fee_payer") and ev["fee_payer"] != addr:
                fee_payers_by_subject[addr].add(ev["fee_payer"])
            elif sig and len(fee_payers_by_subject[addr]) < 1 and time.monotonic() + 2.5 < deadline:
                # Sample up to 1 receipt per subject to check independent fee payer if time permits
                try:
                    tr_full = tracer(sig)
                    accts = tr_full.get("accounts") or []
                    if accts and accts[0].get("address") and accts[0]["address"] != addr:
                        fee_payers_by_subject[addr].add(accts[0]["address"])
                except Exception:
                    pass

    links = []
    seen_link = set()

    def add_link(a, b, signal, tier, confidence, detail, *, cluster_eligible=True, evidence_key=None):
        pair = tuple(sorted((a, b)))
        lkey = (pair[0], pair[1], signal, evidence_key or "")
        if a == b or lkey in seen_link:
            return
        seen_link.add(lkey)
        links.append({
            "source": a, "target": b, "signal": signal, "tier": tier,
            "confidence": round(float(confidence), 2), "cluster_eligible": cluster_eligible,
            "evidence_key": evidence_key, "detail": detail,
        })

    # 1. Cryptographic Proof: Upgrade authority ownership & shared upgrade authority across programs
    by_auth = defaultdict(list)
    for prog, auth in authority_of.items():
        by_auth[auth].append(prog)
        if auth in subjects:
            add_link(auth, prog, "program_upgrade_authority", "cryptographic_proof", 1.0,
                     f"{auth} is the finalized on-chain upgrade authority of executable program {prog}.",
                     evidence_key=prog)
    for auth, progs in by_auth.items():
        for i in range(len(progs)):
            for j in range(i + 1, len(progs)):
                add_link(progs[i], progs[j], "shared_upgrade_authority", "cryptographic_proof", 1.0,
                         f"Both executable programs share finalized on-chain upgrade authority {auth}.",
                         evidence_key=auth)

    # 2. Strong Lead: Direct SOL funding or shared SOL funder
    for i in range(len(subjects)):
        a = subjects[i]
        for j in range(i + 1, len(subjects)):
            b = subjects[j]
            if b in funders_by_subject.get(a, set()):
                add_link(b, a, "direct_sol_funder", "strong_lead", 0.75,
                         f"{b} directly funded {a} with native SOL.", evidence_key=b)
            elif a in funders_by_subject.get(b, set()):
                add_link(a, b, "direct_sol_funder", "strong_lead", 0.75,
                         f"{a} directly funded {b} with native SOL.", evidence_key=a)
            shared_f = funders_by_subject.get(a, set()) & funders_by_subject.get(b, set())
            for funder in sorted(shared_f)[:2]:
                add_link(a, b, "shared_sol_funder", "strong_lead", 0.75,
                         f"Both wallets received inbound native SOL from shared funder {funder}.",
                         evidence_key=funder)

            # 3. Moderate Lead: Shared non-self fee payer sponsor
            shared_fp = (fee_payers_by_subject.get(a, set()) & fee_payers_by_subject.get(b, set())) - PUBLIC_INFRASTRUCTURE
            for fp in sorted(shared_fp)[:2]:
                add_link(a, b, "shared_fee_payer", "moderate_lead", 0.45,
                         f"Shared transaction fee payer {fp} (sponsorship signal; does not alone prove common signing control).",
                         evidence_key=fp)

            # 4. Timing Lead: Same finalized slot or Jito-tipped execution within <= 2 slots
            shared_slots = slots_by_subject.get(a, set()) & slots_by_subject.get(b, set())
            if shared_slots:
                s0 = min(shared_slots)
                both_jito = bool(jito_slots_by_subject.get(a, set()) & jito_slots_by_subject.get(b, set()))
                add_link(a, b, "same_slot_jito_cohort" if both_jito else "same_slot_cohort", "timing_lead",
                         0.40 if both_jito else 0.35,
                         f"Co-executed in finalized slot {s0}" + (" with Jito tip transfers (relay bundle membership unresolved without bundle ID)." if both_jito else "."),
                         cluster_eligible=False, evidence_key=str(s0))

            # 5. Context Overlap: Shared counterparty (explicitly mark public bridges/DEXs ineligible for entity merging)
            shared_cp = counterparties_by_subject.get(a, set()) & counterparties_by_subject.get(b, set())
            for cp in sorted(shared_cp)[:3]:
                is_pub = cp in PUBLIC_INFRASTRUCTURE
                add_link(a, b, "shared_public_infrastructure" if is_pub else "shared_counterparty",
                         "context_overlap", 0.10 if is_pub else 0.30,
                         f"Both interacted with {'public bridge/protocol infrastructure' if is_pub else 'shared counterparty'} {cp}.",
                         cluster_eligible=False, evidence_key=cp)

    # Build clusters via Union-Find using only cluster_eligible links >= min_confidence
    uf = _UnionFind(subjects)
    for lk in links:
        if lk["cluster_eligible"] and lk["confidence"] >= float(min_confidence):
            uf.union(lk["source"], lk["target"])

    grouped = defaultdict(list)
    for s in subjects:
        grouped[uf.find(s)].append(s)

    clusters = []
    for idx, members in enumerate(sorted(grouped.values(), key=lambda g: -len(g)), 1):
        mset = set(members)
        c_links = [lk for lk in links if lk["source"] in mset and lk["target"] in mset]
        top_tier = "isolated"
        if any(lk["tier"] == "cryptographic_proof" for lk in c_links):
            top_tier = "cryptographic_proof"
        elif any(lk["tier"] == "strong_lead" for lk in c_links):
            top_tier = "strong_lead"
        elif any(lk["tier"] == "moderate_lead" for lk in c_links):
            top_tier = "moderate_lead"
        clusters.append({
            "cluster_id": f"cluster-{idx}",
            "size": len(members),
            "highest_evidence_tier": top_tier,
            "members": members,
            "supporting_links": len(c_links),
        })

    # Also build ready-to-render graph nodes & edges for Casebook Case Graph
    graph_nodes = [
        {
            "id": s, "label": (f"Program {s[:7]}…" if s in authority_of else s[:7] + "…" + s[-5:]),
            "chain": "solana", "category": "protocol" if s in authority_of else ("attacker" if s == subjects[0] else "wallet"),
            "x": 60 + (i % 4) * 280, "y": 70 + (i // 4) * 150,
            "note": f"Upgrade authority: {authority_of[s]}" if s in authority_of else "",
        }
        for i, s in enumerate(subjects)
    ]
    graph_edges = [
        {
            "id": f"cl-{i + 1}", "source": lk["source"], "target": lk["target"],
            "asset": lk["signal"], "chain": "solana", "amount": lk["confidence"], "tx_count": 1,
            "label": f"{lk['signal']} ({lk['tier']})", "signatures": [],
        }
        for i, lk in enumerate(links)
    ]

    return {
        "analyzed_at": datetime.now(timezone.utc).isoformat(),
        "seed_count": len(raw_list),
        "cohort_size": len(subjects),
        "scanned_subjects": scanned_subjects,
        "partial": partial,
        "expanded_from_single_seed": expanded_from_seed,
        "min_confidence": float(min_confidence),
        "clusters": clusters,
        "links": sorted(links, key=lambda l: -l["confidence"]),
        "graph": {"nodes": graph_nodes, "edges": graph_edges, "memos": []},
        "methodology_note": (
            "Only cryptographic_proof, strong_lead (funding), and moderate_lead (shared fee payer) links above "
            "min_confidence merge clusters; public bridges, Jito tips, and same-slot timing remain explicit context leads."
        ),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("addresses", nargs="+", help="One seed Solana address or multiple cohort addresses")
    parser.add_argument("--min-confidence", type=float, default=0.45)
    args = parser.parse_args()
    try:
        print(json.dumps(analyze_cluster(args.addresses, min_confidence=args.min_confidence), indent=2))
    except (OSError, ValueError, RuntimeError) as err:
        parser.exit(1, f"{err}\n")
