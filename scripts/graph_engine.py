"""Receipt-backed multi-chain investigation graph engine, directional expansion, node markers, JSON Canvas & Mermaid export."""

import argparse
from collections import defaultdict
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path

from evidence import ROOT, valid_key
from multichain import EVM_ADDR_RE, inspect_evm_address
from wallet import wallet_history


CATEGORY_CANVAS_COLOR = {
    "attacker": "1",      # red
    "exploit": "1",
    "funder": "2",        # orange
    "poisoning": "2",
    "bridge": "3",        # yellow
    "protocol": "5",      # cyan
    "collector": "6",     # purple
    "breakout": "1",
    "victim": "4",        # green
    "bounty": "4",
    "wallet": "5",
}


def compute_node_markers(nodes, edges):
    """Attach inflow/outflow/age/retained-flow markers to every graph node."""
    stats = defaultdict(lambda: {
        "in_edges": 0, "out_edges": 0, "in_txs": 0, "out_txs": 0,
        "in_by_asset": defaultdict(float), "out_by_asset": defaultdict(float),
        "first_slot": None, "last_slot": None,
    })
    for edge in edges:
        src, dst = edge.get("source"), edge.get("target")
        asset = edge.get("asset") or "SOL"
        amt = float(edge.get("amount") or 0.0)
        tx_cnt = int(edge.get("tx_count") or 1)
        slot = edge.get("slot")
        if src:
            st = stats[src]
            st["out_edges"] += 1
            st["out_txs"] += tx_cnt
            st["out_by_asset"][asset] += amt
            if isinstance(slot, int):
                st["first_slot"] = slot if st["first_slot"] is None else min(st["first_slot"], slot)
                st["last_slot"] = slot if st["last_slot"] is None else max(st["last_slot"], slot)
        if dst:
            st = stats[dst]
            st["in_edges"] += 1
            st["in_txs"] += tx_cnt
            st["in_by_asset"][asset] += amt
            if isinstance(slot, int):
                st["first_slot"] = slot if st["first_slot"] is None else min(st["first_slot"], slot)
                st["last_slot"] = slot if st["last_slot"] is None else max(st["last_slot"], slot)

    enriched = []
    for node in nodes:
        nid = node["id"]
        st = stats[nid]
        in_map = {k: round(v, 6) for k, v in st["in_by_asset"].items() if v > 0}
        out_map = {k: round(v, 6) for k, v in st["out_by_asset"].items() if v > 0}
        retained = {}
        for asset, inflow in in_map.items():
            outflow = out_map.get(asset, 0.0)
            if inflow > 0:
                retained[asset] = round(max(0.0, (inflow - outflow) / inflow), 4)
        enriched.append({
            **node,
            "markers": {
                "in_edges": st["in_edges"], "out_edges": st["out_edges"],
                "in_txs": st["in_txs"], "out_txs": st["out_txs"],
                "inflow_by_asset": in_map, "outflow_by_asset": out_map,
                "retained_ratio": retained,
                "first_slot": st["first_slot"], "last_slot": st["last_slot"],
            },
        })
    return enriched


def expand_node_graph(address, *, chain="solana", direction="both", min_amount=0.0, asset=None,
                      limit=15, history_fn=None, evm_fn=None):
    """Directional graph expand: fetch receipt-backed counterparties for a node."""
    clean_dir = str(direction or "both").strip().lower()
    if clean_dir not in ("in", "out", "both"):
        raise ValueError("Direction must be in, out, or both.")
    threshold = max(0.0, float(min_amount or 0.0))
    addr = str(address or "").strip()

    nodes_map = {}
    edges_map = {}

    if EVM_ADDR_RE.fullmatch(addr) or chain in ("ethereum", "arbitrum", "base"):
        evm_chain = chain if chain in ("ethereum", "arbitrum", "base") else "ethereum"
        addr_norm = addr.lower()
        data = (evm_fn or inspect_evm_address)(addr_norm, evm_chain, limit=limit)
        nodes_map[addr_norm] = {
            "id": addr_norm, "label": data.get("contract_name") or (addr_norm[:8] + "…" + addr_norm[-4:]),
            "chain": evm_chain, "category": "protocol" if data.get("is_contract") else "wallet",
            "x": 360, "y": 220, "note": f"{data['balance_native']} {data['symbol']} · nonce {data['nonce']}",
        }
        in_idx, out_idx = 0, 0
        # Combine native ETH transactions AND decoded ERC-20 token transfers so token drains trace across hops!
        combined_flows = []
        for tx in data.get("transactions") or []:
            v_nat = float(tx.get("value_native") or 0.0)
            if v_nat > 0:
                combined_flows.append({
                    "from": tx.get("from"), "to": tx.get("to"), "amount": v_nat,
                    "asset": data["symbol"], "hash": tx.get("hash"), "block": tx.get("block"),
                    "to_name": tx.get("to_name"), "poisoning_flag": tx.get("poisoning_flag"),
                })
        for tr in data.get("erc20_transfers") or []:
            t_amt = float(tr.get("amount") or 0.0)
            if t_amt > 0:
                is_spoof = bool(tr.get("spoofed_token"))
                combined_flows.append({
                    "from": tr.get("from"), "to": tr.get("to"), "amount": t_amt,
                    "asset": tr.get("token") or "ERC20", "hash": tr.get("hash"), "block": tr.get("block"),
                    "to_name": tr.get("token_name"),
                    "poisoning_flag": {"reason": "lookalike_vanity_dust"} if is_spoof else None,
                })

        for flow in combined_flows:
            amt = float(flow.get("amount") or 0.0)
            if amt < threshold:
                continue
            flow_asset = flow.get("asset") or data["symbol"]
            if asset and flow_asset.lower() != str(asset).lower():
                continue
            frm = (flow.get("from") or "").lower()
            to = (flow.get("to") or "").lower()
            if not (frm and to) or frm == to:
                continue
            is_in = to == addr_norm
            is_out = frm == addr_norm
            if clean_dir == "in" and not is_in:
                continue
            if clean_dir == "out" and not is_out:
                continue
            peer = frm if is_in else to
            poisoned = bool((flow.get("poisoning_flag") or {}).get("reason") == "lookalike_vanity_dust")
            if peer not in nodes_map:
                if is_in:
                    in_idx += 1
                    x, y = 80, 80 + in_idx * 105
                else:
                    out_idx += 1
                    x, y = 660, 80 + out_idx * 105
                nodes_map[peer] = {
                    "id": peer, "label": (flow.get("to_name") if is_out and flow_asset == data["symbol"] else None) or (peer[:8] + "…" + peer[-4:]),
                    "chain": evm_chain, "category": "poisoning" if poisoned else "wallet",
                    "x": x, "y": y, "note": "Flagged address-poisoning lookalike dust" if poisoned else "",
                }
            ekey = (frm, to, flow_asset)
            if ekey not in edges_map:
                edges_map[ekey] = {
                    "id": f"e-{sha256(str(ekey).encode()).hexdigest()[:10]}",
                    "source": frm, "target": to, "asset": flow_asset, "chain": evm_chain,
                    "amount": 0.0, "tx_count": 0, "signatures": [], "slot": flow.get("block"),
                    "label": "", "poisoning": poisoned,
                }
            e = edges_map[ekey]
            e["amount"] = round(e["amount"] + amt, 6)
            e["tx_count"] += 1
            if flow.get("hash") and flow["hash"] not in e["signatures"] and len(e["signatures"]) < 8:
                e["signatures"].append(flow["hash"])
            e["label"] = f"{e['amount']:,.4f} {e['asset']} ({e['tx_count']} tx)"
    else:
        if not valid_key(addr, 32):
            raise ValueError("Enter a valid Solana or 0x EVM address to expand.")
        page = (history_fn or wallet_history)(addr)
        nodes_map[addr] = {
            "id": addr, "label": addr[:7] + "…" + addr[-5:], "chain": "solana",
            "category": "wallet", "x": 380, "y": 240, "note": "Expanded Solana subject",
        }
        in_idx, out_idx = 0, 0
        for ev in (page.get("events") or [])[:limit]:
            sig = ev.get("signature")
            slot = ev.get("slot")
            for tr in ev.get("transfers") or []:
                tr_asset = tr.get("asset") or "SOL"
                if asset and tr_asset != asset:
                    continue
                dec = int(tr.get("decimals") if tr.get("decimals") is not None else (9 if tr_asset == "SOL" else 6))
                amt = int(tr.get("atomic") or 0) / (10 ** dec)
                if amt < threshold:
                    continue
                src = tr.get("source_owner") or tr.get("source")
                dst = tr.get("destination_owner") or tr.get("destination")
                if not (src and dst) or src == dst:
                    continue
                is_in = dst == addr
                is_out = src == addr
                if not (is_in or is_out):
                    continue
                if clean_dir == "in" and not is_in:
                    continue
                if clean_dir == "out" and not is_out:
                    continue
                peer = src if is_in else dst
                if peer not in nodes_map:
                    if is_in:
                        in_idx += 1
                        x, y = 70, 60 + in_idx * 100
                    else:
                        out_idx += 1
                        x, y = 700, 60 + out_idx * 100
                    nodes_map[peer] = {
                        "id": peer, "label": peer[:7] + "…" + peer[-5:], "chain": "solana",
                        "category": "wallet", "x": x, "y": y, "note": "",
                    }
                sym = "SOL" if tr_asset == "SOL" else (tr_asset[:6] + "…")
                ekey = (src, dst, tr_asset)
                if ekey not in edges_map:
                    edges_map[ekey] = {
                        "id": f"e-{sha256(str(ekey).encode()).hexdigest()[:10]}",
                        "source": src, "target": dst, "asset": sym, "mint": tr_asset, "chain": "solana",
                        "amount": 0.0, "tx_count": 0, "signatures": [], "slot": slot, "label": "",
                    }
                e = edges_map[ekey]
                e["amount"] = round(e["amount"] + amt, 6)
                e["tx_count"] += 1
                if sig and sig not in e["signatures"] and len(e["signatures"]) < 8:
                    e["signatures"].append(sig)
                e["label"] = f"{e['amount']:,.4f} {sym} ({e['tx_count']} tx)"

    edges = list(edges_map.values())
    nodes = compute_node_markers(list(nodes_map.values()), edges)
    return {"seed": addr, "direction": clean_dir, "min_amount": threshold, "nodes": nodes, "edges": edges}


JITO_TIP_ACCOUNTS = {
    "96gYZGLnJYVFmbjzopPSU6QiEV5fGqZNyN9nmNhvrZU5",
    "HFqU5x63VTqvQss8hp11i4wVV8bD44PvwucfZ2bU7gRe",
    "Cw8CFyM9FkoMi7K7Crf6HNQqf4uEMzpKw6QNghXLvLkY",
    "ADaUMid9yfUytqMBgopwjb2DTLSokTSzL1zt6iGPaS49",
    "DfXygSm4jCyNCybVYYK6DwvWqjKee8pbDmJGcLWNDXjh",
    "ADuUkR4vqLUMWXxW9gh6D6L8pMSawimctcNZ5pGwDcEt",
    "DttWaMuVvTiduZRnguLF7jNxTgiMBZ1hyAumKUiL2KRL",
    "3AVi9Tg9Uo68tJfuvoKvqKNWKkC5wPdSSdeBnizKZ6jT",
}

BRIDGE_EXIT_PROGRAMS = {
    "99vQwtBwYtrqqD9YSXbdum3KBdxPAVxYTaQ3cfnJSrN2": "Relay Protocol",
    "mayan34VedncxdK2XobtvWFDXQASUTBXhUVzt2kKgny": "Mayan Swift",
    "CCTPV2Sm4AdWt5296sk4P66VBZ7bEhcARwFaaS9YPbeC": "Circle CCTP V2",
}


def auto_trace(seed_address, *, chain="solana", direction="out", max_hops=2, min_amount=1.0,
               max_nodes=18, skip_jito_tips=True, history_fn=None, evm_fn=None):
    """Autonomous multi-hop BFS fund-flow tracer enforcing chronological ordering & skipping Jito/poisoning noise."""
    clean_dir = str(direction or "out").strip().lower()
    if clean_dir not in ("in", "out", "both"):
        raise ValueError("Direction must be in, out, or both.")
    hops_cap = min(max(int(max_hops or 2), 1), 3)
    node_cap = min(max(int(max_nodes or 18), 4), 32)
    threshold = max(0.0, float(min_amount or 0.0))
    addr = str(seed_address or "").strip()

    is_evm = bool(EVM_ADDR_RE.fullmatch(addr)) or chain in ("ethereum", "arbitrum", "base")
    effective_chain = (chain if chain in ("ethereum", "arbitrum", "base") else "ethereum") if is_evm else "solana"
    if not is_evm and not valid_key(addr, 32):
        raise ValueError("Enter a valid Solana or 0x EVM seed address for Auto-Trace.")
    if is_evm:
        addr = addr.lower()

    nodes_map = {}
    edges_map = {}
    bridge_exits_detected = []
    skipped_noise = []
    frontier = [(addr, 0, None)]  # (address, hop_depth, boundary_slot_or_block)
    visited = set()

    while frontier and len(nodes_map) < node_cap:
        current_addr, depth, boundary_slot = frontier.pop(0)
        if current_addr in visited:
            continue
        visited.add(current_addr)

        try:
            exp = expand_node_graph(
                current_addr, chain=effective_chain, direction=clean_dir,
                min_amount=threshold, limit=18, history_fn=history_fn, evm_fn=evm_fn,
            )
        except Exception:
            continue

        for n in exp.get("nodes") or []:
            nid = n["id"]
            if nid in JITO_TIP_ACCOUNTS and skip_jito_tips:
                skipped_noise.append({"address": nid, "reason": "jito_tip_account"})
                continue
            if n.get("category") == "poisoning":
                skipped_noise.append({"address": nid, "reason": "address_poisoning_dust"})
                continue
            if nid not in nodes_map and len(nodes_map) < node_cap:
                col_x = 60 + depth * 310 + (0 if nid == current_addr else (310 if clean_dir != "in" else -310))
                row_y = 60 + (len(nodes_map) % 6) * 125
                nodes_map[nid] = {
                    **n,
                    "hop": depth if nid == current_addr else depth + 1,
                    "x": max(40, col_x), "y": row_y,
                    "category": "attacker" if nid == addr else n.get("category", "wallet"),
                }

        next_candidates = []
        for e in exp.get("edges") or []:
            src, dst = e.get("source"), e.get("target")
            if e.get("poisoning") or (skip_jito_tips and (src in JITO_TIP_ACCOUNTS or dst in JITO_TIP_ACCOUNTS)):
                continue
            if src not in nodes_map or dst not in nodes_map:
                continue
            slot = e.get("slot")
            # Enforce chronological monotonicity across hops
            if boundary_slot is not None and isinstance(slot, int):
                if clean_dir == "out" and slot < boundary_slot:
                    continue
                if clean_dir == "in" and slot > boundary_slot:
                    continue
            ekey = (src, dst, e.get("asset"))
            if ekey not in edges_map:
                edges_map[ekey] = e
            peer = dst if src == current_addr else src
            if peer in BRIDGE_EXIT_PROGRAMS:
                bridge_exits_detected.append({"program": peer, "protocol": BRIDGE_EXIT_PROGRAMS[peer], "edge": e})
            elif depth + 1 < hops_cap and peer not in visited:
                next_candidates.append((float(e.get("amount") or 0.0), peer, depth + 1, slot))

        # Prioritize highest-value flows for next hop
        next_candidates.sort(key=lambda t: t[0], reverse=True)
        for _, peer, next_depth, next_slot in next_candidates[:4]:
            frontier.append((peer, next_depth, next_slot))

    edges = list(edges_map.values())
    nodes = compute_node_markers(list(nodes_map.values()), edges)
    return {
        "seed": addr, "chain": effective_chain, "direction": clean_dir,
        "max_hops": hops_cap, "min_amount": threshold,
        "node_count": len(nodes), "edge_count": len(edges),
        "nodes": nodes, "edges": edges,
        "bridge_exits_detected": bridge_exits_detected,
        "skipped_noise": skipped_noise[:20],
        "review_note": "Auto-Trace candidates follow chronological transfer edges while excluding Jito tips and vanity dust; verify each hop receipt before attributing entity control.",
    }


def assemble_graph_from_observations(question, seed, observations):
    """Automatically build a Casebook Graph + SHA-256 Evidence Locker directly from Anadu's live tool observations."""
    nodes_map = {}
    edges_map = {}
    items = []
    memos = []

    def add_node(nid, *, label=None, chain="solana", category="wallet", note=""):
        if not nid or not isinstance(nid, str):
            return
        if nid in nodes_map:
            existing = nodes_map[nid]
            if label and existing["label"].endswith("…"):
                existing["label"] = label
            if category != "wallet" and existing["category"] == "wallet":
                existing["category"] = category
            if note and note not in existing["note"]:
                existing["note"] = (existing["note"] + " · " + note).strip(" ·")
            return
        idx = len(nodes_map)
        col = idx % 4
        row = idx // 4
        nodes_map[nid] = {
            "id": nid,
            "label": label or (nid[:8] + "…" + nid[-4:] if len(nid) > 16 else nid),
            "chain": chain,
            "category": category,
            "x": 50 + col * 290,
            "y": 60 + row * 155,
            "note": note,
        }

    def add_edge(src, dst, *, asset="SOL", chain="solana", amount=0.0, tx_count=1,
                 label="", sig=None, slot=None, bridge=False, poisoning=False):
        if not (src and dst) or src == dst:
            return
        ekey = (src, dst, asset, bool(poisoning))
        if ekey not in edges_map:
            edges_map[ekey] = {
                "id": f"ag-{sha256(str(ekey).encode()).hexdigest()[:10]}",
                "source": src, "target": dst, "asset": asset, "chain": chain,
                "amount": 0.0, "tx_count": 0, "signatures": [], "slot": slot,
                "label": label, "bridge": bridge, "poisoning": poisoning,
            }
        e = edges_map[ekey]
        e["amount"] = round(e["amount"] + float(amount or 0.0), 6)
        e["tx_count"] += int(tx_count or 1)
        if sig and sig not in e["signatures"] and len(e["signatures"]) < 8:
            e["signatures"].append(sig)
        if not e["label"]:
            e["label"] = f"{e['amount']:,.4f} {asset} ({e['tx_count']} tx)" if e["amount"] else asset

    for obs in observations or []:
        if "proof" in obs:
            p = obs["proof"]
            memos.append({
                "title": f"Lean 4 Proof ({p.get('kind', 'check')})",
                "text": f"Status: {p.get('status')} · Theorem: {p.get('theorem') or p.get('reason') or 'checked'}",
                "x": 40 + len(memos) * 340, "y": -200,
            })
            continue
        req = obs.get("request")
        res = obs.get("result")
        if not (isinstance(req, dict) and isinstance(res, dict)):
            continue
        tool = req.get("tool")
        key = str(req.get("key") or "")
        ev_id = obs.get("evidence") or ""
        item_entry = {"kind": tool, "title": f"{ev_id} · {tool} ({key[:14]})", "key": key, "note": ""}
        item_entry["sha256"] = sha256(json.dumps({"tool": tool, "key": key, "result": res}, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

        if tool in ("auto_trace", "graph"):
            for n in res.get("nodes") or []:
                add_node(n.get("id"), label=n.get("label"), chain=n.get("chain", "solana"),
                         category=n.get("category", "wallet"), note=n.get("note", ""))
            for e in res.get("edges") or []:
                add_edge(e.get("source"), e.get("target"), asset=e.get("asset", "SOL"),
                         chain=e.get("chain", "solana"), amount=e.get("amount", 0),
                         tx_count=e.get("tx_count", 1), label=e.get("label", ""),
                         sig=(e.get("signatures") or [None])[0], slot=e.get("slot"),
                         bridge=bool(e.get("bridge")), poisoning=bool(e.get("poisoning")))
            item_entry["note"] = f"{len(res.get('nodes') or [])} nodes · {len(res.get('edges') or [])} edges"

        elif tool == "program":
            dep = res.get("deployment") or {}
            auth = dep.get("upgrade_authority")
            idl_st = (res.get("interface") or {}).get("status")
            add_node(key, label=f"Program {key[:7]}…", chain="solana", category="protocol",
                     note=f"Deployed @ slot {dep.get('slot')} · IDL: {idl_st}")
            if auth:
                add_node(auth, label=f"Authority {auth[:7]}…", chain="solana", category="attacker",
                         note=f"Upgrade authority of {key[:8]}…")
                add_edge(auth, key, asset="AUTH", chain="solana", label="Upgrade authority", slot=dep.get("slot"))
            item_entry["note"] = f"Slot {dep.get('slot')} · Authority {auth or 'immutable'}"

        elif tool == "bridge_agg":
            pm = res.get("primary_match") or {}
            if pm.get("order_id") and pm.get("dest_address"):
                trader = pm.get("trader") or (seed or {}).get("address") or key[:12]
                add_node(trader, chain="solana", category="attacker")
                add_node("mayan34VedncxdK2XobtvWFDXQASUTBXhUVzt2kKgny", label="Mayan Swift Bridge", chain="solana", category="bridge")
                add_node(pm["dest_address"], label="ETH Bridge Collector", chain=pm.get("dest_chain", "ethereum"), category="collector")
                add_edge(trader, "mayan34VedncxdK2XobtvWFDXQASUTBXhUVzt2kKgny", asset=pm.get("from_token", "SOL"),
                         amount=float(pm.get("from_amount") or 0), label=f"{pm.get('from_amount')} {pm.get('from_token')} via Mayan",
                         sig=key, bridge=True)
                add_edge("mayan34VedncxdK2XobtvWFDXQASUTBXhUVzt2kKgny", pm["dest_address"], asset=pm.get("to_token", "ETH"),
                         chain=pm.get("dest_chain", "ethereum"), amount=float(pm.get("to_amount") or 0),
                         label=f"{pm.get('to_amount')} {pm.get('to_token')} fulfill", sig=pm.get("fulfill_tx"), bridge=True)
                item_entry["note"] = f"{pm.get('protocol')} -> {pm.get('dest_address')}"
            elif pm.get("deposit"):
                dep = pm["deposit"]
                sender, vault = dep.get("sender"), dep.get("vault")
                amt_sol = int(dep.get("amount_atomic") or 0) / 1e9 if str(dep.get("amount_atomic") or "").isdigit() else 0.0
                if sender and vault:
                    add_node(sender, chain="solana", category="attacker")
                    add_node(vault, label="Relay Depository Vault", chain="solana", category="bridge")
                    add_edge(sender, vault, asset="SOL", amount=amt_sol, label=f"{amt_sol:,.2f} SOL (Relay)",
                             sig=key, slot=dep.get("slot"), bridge=True)
                item_entry["note"] = f"Relay {dep.get('instruction')} · id {str(pm.get('request_id') or '')[:14]}…"

        elif tool == "multichain":
            ch = res.get("chain", "ethereum")
            if res.get("kind") == "tx":
                tts = res.get("token_transfers") or []
                if tts:
                    for tr in tts[:10]:
                        src, dst = tr.get("from"), tr.get("to")
                        if src and dst:
                            add_node(src, chain=ch, category="victim" if res.get("from") and src.lower() != res["from"].lower() else "breakout")
                            add_node(dst, chain=ch, category="collector")
                            sym = tr.get("token") or "ERC20"
                            amt = float(tr.get("amount") or 0) if isinstance(tr.get("amount"), (int, float)) else 0.0
                            usd_s = f" (~${tr['usd_estimate']:,.0f})" if tr.get("usd_estimate") else ""
                            add_edge(src, dst, asset=sym, chain=ch, amount=amt, sig=key, slot=res.get("block"),
                                     label=f"{tr.get('amount')} {sym}{usd_s}")
                    item_entry["note"] = f"{ch} block {res.get('block')} · {len(tts)} token transfer(s)"
                elif res.get("from") and res.get("to"):
                    add_node(res["from"], chain=ch, category="breakout")
                    add_node(res["to"], chain=ch, category="protocol")
                    add_edge(res["from"], res["to"], asset="ETH" if ch != "bitcoin" else "BTC", chain=ch,
                             amount=float(res.get("value_native") or 0), sig=key, slot=res.get("block"),
                             label=f"{res.get('value_native')} ({res.get('status')})")
                    item_entry["note"] = f"{ch} block {res.get('block')} · {res.get('value_native')}"
            elif res.get("kind") == "address" and res.get("address"):
                addr = res["address"]
                add_node(addr, label=res.get("contract_name") or (addr[:8] + "…" + addr[-4:]),
                         chain=ch, category="collector", note=f"{res.get('balance_native')} {res.get('symbol')}")
                for alert in res.get("poisoning_alerts") or []:
                    spoof = alert.get("spoof_address")
                    if spoof:
                        add_node(spoof, label="Address Poisoning Decoy", chain=ch, category="poisoning",
                                 note=f"Mimics {alert.get('mimics')}")
                        add_edge(spoof, addr, asset=res.get("symbol", "ETH"), chain=ch, amount=1e-9,
                                 sig=alert.get("tx"), poisoning=True, label="POISONING DUST")
                item_entry["note"] = f"{res.get('balance_native')} {res.get('symbol')} · {len(res.get('poisoning_alerts') or [])} poisoning alerts"

        elif tool == "trace":
            pifs = res.get("program_interfaces") or {}
            for pid in list(pifs.keys())[:4]:
                if pid not in ("11111111111111111111111111111111", "ComputeBudget111111111111111111111111111111",
                               "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA", "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL"):
                    add_node(pid, label=f"Program {pid[:7]}…", chain="solana", category="protocol")
            item_entry["note"] = f"Slot {res.get('slot')} · Lean: {(res.get('balance_check') or {}).get('status')}"

        elif tool == "cluster":
            for c in res.get("clusters") or []:
                for m in c.get("members") or []:
                    add_node(m, chain="solana", category="attacker" if c.get("highest_evidence_tier") == "cryptographic_proof" else "wallet",
                             note=f"{c['cluster_id']} ({c['highest_evidence_tier']})")
            for lk in res.get("links") or []:
                add_edge(lk.get("source"), lk.get("target"), asset=lk.get("signal", "link"),
                         amount=float(lk.get("confidence") or 0), label=f"{lk.get('signal')} ({lk.get('tier')})")
            item_entry["note"] = f"{len(res.get('clusters') or [])} clusters · {len(res.get('links') or [])} links"

        elif tool == "scorecard":
            for part in (res.get("participants") or [])[:6]:
                cat = "attacker" if part.get("role") == "initiator_or_extractor" else (
                    "victim" if part.get("role") == "drained_pool_or_vault" else "protocol"
                )
                add_node(part.get("address"), label=part.get("label") or (part["address"][:7] + "…"),
                         chain="solana", category=cat, note=f"{part.get('role')} · SOL {part.get('sol_delta')}")
            for proof in res.get("lean_proofs") or []:
                memos.append({
                    "title": f"Lean 4 Scorecard ({proof.get('claim')})",
                    "text": f"{proof.get('status')} · {proof.get('verified_value_ui')} · {proof.get('theorem', '')}",
                    "x": 40 + len(memos) * 340, "y": -200,
                })
            item_entry["note"] = f"{res.get('transaction_count', 0)} txs · {len(res.get('lean_proofs') or [])} Lean proofs"

        elif tool == "identity":
            if res.get("solana_owner"):
                add_node(res["solana_owner"], label=res.get("domain") or "SNS Owner", chain="solana", category="wallet",
                         note=f"Resolved on-chain {res.get('domain')}")
                item_entry["note"] = f"{res.get('domain')} -> {res.get('solana_owner')}"
            elif res.get("ethereum_address"):
                add_node(res["ethereum_address"], label=res.get("domain") or "ENS Owner", chain="ethereum", category="wallet")
                item_entry["note"] = f"{res.get('domain')} -> {res.get('ethereum_address')}"

        elif tool == "trench_scan":
            tg = res.get("graph") or {}
            for n in tg.get("nodes") or []:
                add_node(n.get("id"), label=n.get("label"), chain=n.get("chain", "solana"),
                         category=n.get("category", "wallet"), note=n.get("note", ""))
            for e in tg.get("edges") or []:
                add_edge(e.get("source"), e.get("target"), asset=e.get("asset", "SOL"),
                         chain=e.get("chain", "solana"), amount=e.get("amount", 0),
                         tx_count=e.get("tx_count", 1), label=e.get("label", ""),
                         sig=(e.get("signatures") or [None])[0], slot=e.get("slot"))
            verdict = res.get("verdict") or {}
            bund = res.get("bundling") or {}
            lp = bund.get("lean_sum_proof")
            if isinstance(lp, dict) and lp.get("status"):
                memos.append({
                    "title": f"Lean 4 Bundle Sum ({verdict.get('risk_level', 'CHECKED')})",
                    "text": f"{lp.get('status')} · {bund.get('bundled_supply_pct', 0)}% across {bund.get('bundled_wallet_count', 0)} wallet(s)",
                    "x": 40 + len(memos) * 340, "y": -200,
                })
            item_entry["note"] = f"{res.get('venue', 'Solana')} · {verdict.get('risk_level', 'CHECKED')} ({verdict.get('risk_score', 0)}/100)"

        items.append(item_entry)

    edges = list(edges_map.values())
    nodes = compute_node_markers(list(nodes_map.values()), edges)
    return {
        "id": f"anadu-{sha256((question or '').encode()).hexdigest()[:10]}",
        "title": f"Anadu Autonomous Case · {(question or 'Investigation')[:72]}",
        "summary": f"Auto-assembled from {len(items)} live Anadu tool reads and {len(memos)} Lean 4 proof check(s).",
        "status": "open",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "graph": {"nodes": nodes, "edges": edges, "memos": memos},
        "items": items,
    }


def export_obsidian_canvas(case_data):
    """Export a Casebook graph to spec-compliant Obsidian JSON Canvas v1.0 (.canvas)."""
    graph = case_data.get("graph") if isinstance(case_data.get("graph"), dict) else case_data
    nodes = graph.get("nodes") or []
    edges = graph.get("edges") or []
    memos = graph.get("memos") or []

    canvas_nodes = []
    node_id_map = {}
    for idx, node in enumerate(nodes):
        cid = f"node-{idx + 1}-{sha256(str(node['id']).encode()).hexdigest()[:8]}"
        node_id_map[node["id"]] = cid
        chain = str(node.get("chain") or "solana").upper()
        cat = str(node.get("category") or "wallet").upper()
        lines = [f"### {node.get('label') or node['id'][:12]}", f"`{node['id']}`", f"**{chain} · {cat}**"]
        if node.get("note"):
            lines.append("")
            lines.append(str(node["note"]))
        markers = node.get("markers") or {}
        if markers.get("inflow_by_asset") or markers.get("outflow_by_asset"):
            lines.append("")
            if markers.get("inflow_by_asset"):
                lines.append("In: " + ", ".join(f"{v:,.4f} {k}" for k, v in markers["inflow_by_asset"].items()))
            if markers.get("outflow_by_asset"):
                lines.append("Out: " + ", ".join(f"{v:,.4f} {k}" for k, v in markers["outflow_by_asset"].items()))
        canvas_nodes.append({
            "id": cid,
            "type": "text",
            "x": int(round(float(node.get("x", (idx % 4) * 340)) * 1.45)),
            "y": int(round(float(node.get("y", (idx // 4) * 220)) * 1.45)),
            "width": 310,
            "height": 170,
            "color": CATEGORY_CANVAS_COLOR.get(node.get("category"), "5"),
            "text": "\n".join(lines),
        })

    for m_idx, memo in enumerate(memos):
        canvas_nodes.append({
            "id": f"memo-{m_idx + 1}",
            "type": "text",
            "x": int(memo.get("x", 40 + m_idx * 340)),
            "y": int(memo.get("y", -220)),
            "width": 320,
            "height": 150,
            "color": "4",
            "text": f"#### {memo.get('title') or 'Analyst Note'}\n\n{memo.get('text') or ''}",
        })

    canvas_edges = []
    for e_idx, edge in enumerate(edges):
        frm = node_id_map.get(edge.get("source"))
        to = node_id_map.get(edge.get("target"))
        if not (frm and to):
            continue
        sig_note = f" [{edge['signatures'][0][:8]}…]" if edge.get("signatures") else ""
        canvas_edges.append({
            "id": f"edge-{e_idx + 1}",
            "fromNode": frm,
            "fromSide": "right",
            "toNode": to,
            "toSide": "left",
            "toEnd": "arrow",
            "color": "1" if edge.get("poisoning") else ("3" if edge.get("bridge") else "5"),
            "label": (edge.get("label") or f"{edge.get('amount', '')} {edge.get('asset', '')}").strip() + sig_note,
        })

    return {"nodes": canvas_nodes, "edges": canvas_edges}


def export_mermaid(case_data):
    """Export a Casebook graph to a Mermaid flowchart block (compatible with Obsidian & GitHub Markdown)."""
    graph = case_data.get("graph") if isinstance(case_data.get("graph"), dict) else case_data
    nodes = graph.get("nodes") or []
    edges = graph.get("edges") or []
    lines = ["flowchart LR"]
    alias = {}
    for idx, node in enumerate(nodes):
        aid = f"N{idx + 1}"
        alias[node["id"]] = aid
        lbl = str(node.get("label") or node["id"][:12]).replace('"', "'")
        chain = str(node.get("chain") or "sol").upper()
        short_id = node["id"][:8] + "…" + node["id"][-4:] if len(node["id"]) > 16 else node["id"]
        lines.append(f'  {aid}["{lbl}<br/>{chain}: {short_id}"]')
    for edge in edges:
        a = alias.get(edge.get("source"))
        b = alias.get(edge.get("target"))
        if a and b:
            lbl = str(edge.get("label") or f"{edge.get('amount', '')} {edge.get('asset', '')}").replace('"', "'")
            arrow = "-.->" if edge.get("poisoning") else "-->"
            lines.append(f'  {a} {arrow}|"{lbl}"| {b}')
    return "\n".join(lines)


def build_hylo_case(*, hylo_map_path=None):
    """Build the receipt-backed Dec 11-12, 2026 Hylo Exploit cross-chain forensic case graph & evidence dossier."""
    source_path = Path(hylo_map_path) if hylo_map_path else None
    if source_path is None:
        for cand in (
            ROOT / "model" / "cases" / "hylo-exploit.json",
            ROOT.parent.parent / "work" / "solana-casebook" / "hylo-full-map.json",
        ):
            if cand.is_file():
                source_path = cand
                break

    relay_sigs = []
    relay_sol = 105556.186258987
    exploit_sigs = []
    if source_path and source_path.is_file():
        raw = json.loads(source_path.read_text(encoding="utf-8"))
        if "graph" in raw and raw.get("id") == "case-hylo-exploit-2026-12":
            return raw
        phases = raw.get("phases") or {}
        attacker = raw.get("attacker", "7FLVBYpdyw8oXjzRSjAGKwfzumE5GjY6y9WM5xqMFoXE")
        relay_lam = 0
        for ev in phases.get("bridge_exits") or []:
            if "99vQwtBwYtrqqD9YSXbdum3KBdxPAVxYTaQ3cfnJSrN2" in (ev.get("programs") or []):
                for x in ev.get("transfers") or []:
                    if x.get("asset") == "SOL" and x.get("source") == attacker and x.get("destination") == "7uTT8Xi5RWXzy7h9XL244GRgEycDYDhLjr3ZyNdXi8pZ":
                        relay_lam += int(x["atomic"])
                        relay_sigs.append(ev["signature"])
        if relay_lam > 0:
            relay_sol = round(relay_lam / 1e9, 6)
        exploit_sigs = [ev["signature"] for ev in (phases.get("exploit_window") or []) if ev.get("success")][:8]

    nodes_raw = [
        {
            "id": "0xFeC419696bafc020c999498de7ccd2ffAF380DfA",
            "label": "180-Day ETH Cluster",
            "chain": "ethereum", "category": "funder", "x": 40, "y": 70,
            "note": "Observed active 180d Ethereum wallet (nonce 241, 0.1380 ETH bal) using same CoW + Relay workflow.",
        },
        {
            "id": "0x076E8513e62C7779f0D6a97B59e6AE10d418b4A3",
            "label": "ETH Seed & Principal",
            "chain": "ethereum", "category": "attacker", "x": 280, "y": 70,
            "note": "Pre-exploit USDT Relay bridge (~$875K, 19:12-19:15 UTC). Received 4,169.3647 ETH consolidation; holds 2,741.3746 ETH after 1,428 ETH breakout.",
        },
        {
            "id": "F7p3dFrjRTbtRp8FRF6qHLomXbKRBzpvBLjtQcfcgmNe",
            "label": "Solana Attacker Funder",
            "chain": "solana", "category": "funder", "x": 40, "y": 270,
            "note": "Seeded attacker genesis gas (0.8737 SOL @ slot 480294097) + 3,956.10 SOL working capital prior to exploit.",
        },
        {
            "id": "7FLVBYpdyw8oXjzRSjAGKwfzumE5GjY6y9WM5xqMFoXE",
            "label": "Hylo Exploit Wallet (SOL)",
            "chain": "solana", "category": "attacker", "x": 300, "y": 270,
            "note": "Executed 11 flash-loan rounds in 12s (slots 480366615-480366672). Upgrade authority of exploit program 3vbBHRPS…; bridged 106,666+ SOL to ETH.",
        },
        {
            "id": "3vbBHRPS4mib1Y7DWCV5Y1mDxzSe47Vr7Cqu3snhU7Gc",
            "label": "Attacker Exploit Program",
            "chain": "solana", "category": "exploit", "x": 300, "y": 460,
            "note": "Deployed @ slot 480297498; upgrade authority = 7FLVBYpd…; no Anchor IDL, unverified source.",
        },
        {
            "id": "HYEXCHtHkBagdStcJCp3xbbb9B7sdMdWXFNj6mdsG4hn",
            "label": "Hylo Exchange + Earn Pool",
            "chain": "solana", "category": "victim", "x": 560, "y": 440,
            "note": "Hylo Exchange (HYEXCH…) & Earn Pool (HysTab…). 13% hyloSOL rate gap vs Sanctum Stake Pool burned 9,863,670 hyUSD (~$5.19M attacker net profit, $2.68M protocol fees, $1.61M to hyloSOL holders).",
        },
        {
            "id": "99vQwtBwYtrqqD9YSXbdum3KBdxPAVxYTaQ3cfnJSrN2",
            "label": "Relay Depository (SOL)",
            "chain": "solana", "category": "bridge", "x": 580, "y": 240,
            "note": "Anchor IDL `relay_depository::deposit_native` -> vault 7uTT8Xi5…. 36 fills moving 105,556.1863 SOL (98.95% of bridged proceeds).",
        },
        {
            "id": "mayan34VedncxdK2XobtvWFDXQASUTBXhUVzt2kKgny",
            "label": "Mayan Swift Bridge",
            "chain": "solana", "category": "bridge", "x": 580, "y": 90,
            "note": "Order SWIFT_V2_0x32a4c0c3… (slot 480368570): 1,109.889 SOL -> 43.8884 ETH fulfilled @ 0x776d8970… in 5 seconds.",
        },
        {
            "id": "0x151355702244245a88d00ae2ce6c9d2d1d6b31ae",
            "label": "ETH Bridge Collector",
            "chain": "ethereum", "category": "collector", "x": 850, "y": 170,
            "note": "Received 36 Relay fills + 1 Mayan fill (4,169.3647 ETH total), then swept in 3 txs (10 + 1,000 + 3,159.3647 ETH) to 0x076E…b4A3. Targeted by lookalike dust poisoning.",
        },
        {
            "id": "0x22280A2c4E20d3C70b934Dc37f38E5359cB2e138",
            "label": "ETH Breakout Wallet",
            "chain": "ethereum", "category": "breakout", "x": 850, "y": 350,
            "note": "Dec 12 07:58-08:03 UTC: received 1 ETH test + 1,427 ETH from 0x076E…b4A3. At 13:07:35 UTC deposited 1,428.02 ETH into Adapter 0x0000…C96D.",
        },
        {
            "id": "0x0000000000bbF5c5Fd284e657F01Bd000933C96D",
            "label": "ETH Adapter (dETH Mint)",
            "chain": "ethereum", "category": "protocol", "x": 1110, "y": 350,
            "note": "Block 26614350 (0x80d7ae04…): received 1,428.01999 ETH from breakout wallet and minted 1,428.02 dETH.",
        },
        {
            "id": "GzyhwK4y7EKPEevAMc2TEpgi1Y3znwj14FUzkHmCMiNP",
            "label": "Hylo Council (Bounty Return)",
            "chain": "solana", "category": "bounty", "x": 850, "y": 490,
            "note": "Confirmed upgrade authority of HYEXCH & HysTab. Squads memo (slot 480452225, RmJ5AgSZ…) offered 10% white-hat bounty for 90% return.",
        },
        {
            "id": "0x076E97cBbb0833cfc0Be4c859cce86860fA6b4A3",
            "label": "Address Poisoning Decoy",
            "chain": "ethereum", "category": "poisoning", "x": 1110, "y": 120,
            "note": "Vanity spoof mimicking 0x076E…b4A3 sending 1e-9 ETH dust to collector 0x1513…. Exclude from attacker cluster!",
        },
    ]

    edges = [
        {
            "id": "hylo-e1", "source": "0xFeC419696bafc020c999498de7ccd2ffAF380DfA",
            "target": "0x076E8513e62C7779f0D6a97B59e6AE10d418b4A3",
            "asset": "ETH/DAI", "chain": "ethereum", "amount": 875.0, "tx_count": 3,
            "label": "Pre-exploit seed cluster (~$875K)", "signatures": ["0x13651584c58d1657e2ed2d838c89e10e96de8a12f5a936342816f1a27ea5a2c0"],
        },
        {
            "id": "hylo-e2", "source": "F7p3dFrjRTbtRp8FRF6qHLomXbKRBzpvBLjtQcfcgmNe",
            "target": "7FLVBYpdyw8oXjzRSjAGKwfzumE5GjY6y9WM5xqMFoXE",
            "asset": "SOL", "chain": "solana", "amount": 3956.9691, "tx_count": 3, "slot": 480294097,
            "label": "Genesis 0.87 SOL + 3,956.1 SOL funding",
            "signatures": [
                "3MdarjtsWrWz2H9g1FaGv5ZLZd6M6q2L3e5aX8rX7yB6g5sP",
                "3VS1nagBCTKgKjnNcm4mWW8xXk5w89pqwVwHZePQu5W6HoPAfiVnKr9kSFKd1f8zuPAbj1qt52RwHsEDLCsith2e",
                "67MsxTN6JajyLqBxbQ3q4X8obdzcXUnTsi9AdKMadkEeMbGKBHXb8z24ijuwsNVcJA1dpP9nUmfk75UEseEzoEvN",
            ],
        },
        {
            "id": "hylo-e3", "source": "7FLVBYpdyw8oXjzRSjAGKwfzumE5GjY6y9WM5xqMFoXE",
            "target": "3vbBHRPS4mib1Y7DWCV5Y1mDxzSe47Vr7Cqu3snhU7Gc",
            "asset": "DEPLOY", "chain": "solana", "amount": 1.0, "tx_count": 1, "slot": 480297498,
            "label": "Deployed exploit program (slot 480297498)", "signatures": [],
        },
        {
            "id": "hylo-e4", "source": "3vbBHRPS4mib1Y7DWCV5Y1mDxzSe47Vr7Cqu3snhU7Gc",
            "target": "HYEXCHtHkBagdStcJCp3xbbb9B7sdMdWXFNj6mdsG4hn",
            "asset": "hyUSD", "chain": "solana", "amount": 9863670.0, "tx_count": 11, "slot": 480366615,
            "label": "11 flash-loan rounds · 9.86M hyUSD burned",
            "signatures": exploit_sigs or [
                "4dmEz8gnRSzfTBxCioZ7c1jwsA4jVkNqpgNGUPWJkQ2uxcpBhxTUtfmVg5a5dBg43xLJBhiLFCogD7XaeqRzzBtN",
                "2WqFMpXzFYpkFyEaimmNz9ZCEhwP5swWQWt63Zs3ftkbvud6BM8XQehZ3a6yVjTrXCD3Vhi4ipgR39QcQQmjtXsk",
                "51S34kQyDsbYHUWDb3TTdxoNoymUVQRPPtHr8hSTFFR8bMqiybCJ7XXHbfrCRheqpUZcUNEEpHUzt5AMonzdzZZz",
                "3zxZ6EsWWVj9iD3QfatUCKbS4T8j2REn52iYakfLE1xdaBigFpHPMzeJfBQMUtRERgkSiXTGurhcoR5ccT4WUHDf",
            ],
        },
        {
            "id": "hylo-e5", "source": "7FLVBYpdyw8oXjzRSjAGKwfzumE5GjY6y9WM5xqMFoXE",
            "target": "99vQwtBwYtrqqD9YSXbdum3KBdxPAVxYTaQ3cfnJSrN2",
            "asset": "SOL", "chain": "solana", "amount": relay_sol, "tx_count": 36, "slot": 480373018, "bridge": True,
            "label": f"{relay_sol:,.2f} SOL via 36 Relay deposit_native fills",
            "signatures": relay_sigs[:6] or [
                "53PUP3rzwMNWLpq536fYmgHn9hR7PQx62o9nzc4iXhQ1edgkDBUf19f9fqPcGCG8Mvh9uUvx6TYjtwtKbWuGf4ga",
                "38WsJdzb8DfJaoKCTYTJQhe3wvDc27GokTbUf2yKWw3o2rfr2CDhiJs1Y59hYmgKZjcjC5Dd1ro9qbF8gv3mLkhw",
            ],
        },
        {
            "id": "hylo-e6", "source": "7FLVBYpdyw8oXjzRSjAGKwfzumE5GjY6y9WM5xqMFoXE",
            "target": "mayan34VedncxdK2XobtvWFDXQASUTBXhUVzt2kKgny",
            "asset": "SOL", "chain": "solana", "amount": 1109.889, "tx_count": 1, "slot": 480368570, "bridge": True,
            "label": "1,109.889 SOL via Mayan Swift V2",
            "signatures": ["4Q8YuFG241guzDtcq96V61Z959guNa68e2MKPCytjeRPQ6sC8Q9D2S7Y63ywKBbaJvEJeqBtZx6oJfzcnnxBcsWw"],
        },
        {
            "id": "hylo-e7", "source": "99vQwtBwYtrqqD9YSXbdum3KBdxPAVxYTaQ3cfnJSrN2",
            "target": "0x151355702244245a88d00ae2ce6c9d2d1d6b31ae",
            "asset": "ETH", "chain": "ethereum", "amount": 4125.476, "tx_count": 36, "bridge": True,
            "label": "36 Relay SOL->ETH fills (4,125.48 ETH)", "signatures": [],
        },
        {
            "id": "hylo-e8", "source": "mayan34VedncxdK2XobtvWFDXQASUTBXhUVzt2kKgny",
            "target": "0x151355702244245a88d00ae2ce6c9d2d1d6b31ae",
            "asset": "ETH", "chain": "ethereum", "amount": 43.8884, "tx_count": 1, "bridge": True,
            "label": "Mayan Swift fulfill (43.8884 ETH)",
            "signatures": ["0x776d8970358406487ffb27137a017b64bfea2e1ffc1b3f08a8d892543b47ccdb"],
        },
        {
            "id": "hylo-e9", "source": "0x151355702244245a88d00ae2ce6c9d2d1d6b31ae",
            "target": "0x076E8513e62C7779f0D6a97B59e6AE10d418b4A3",
            "asset": "ETH", "chain": "ethereum", "amount": 4169.3647, "tx_count": 3,
            "label": "4,169.3647 ETH sweep (10 + 1,000 + 3,159.36)",
            "signatures": [
                "0xc1a6fa66c426727ca74f3b83e1dbf9c0e96a409268129016f1baa059326101e7",
                "0xca80c5c2026d7ac5fbe826a0a869af72489987d96fe67dbb380e2b3ac939b061",
                "0xda156db115241830bb44117f8d7219bd4ef0286c2d729e6c0fbe48a3bafba238",
            ],
        },
        {
            "id": "hylo-e10", "source": "0x076E8513e62C7779f0D6a97B59e6AE10d418b4A3",
            "target": "0x22280A2c4E20d3C70b934Dc37f38E5359cB2e138",
            "asset": "ETH", "chain": "ethereum", "amount": 1428.0, "tx_count": 2,
            "label": "Dec 12 breakout: 1 ETH test + 1,427 ETH",
            "signatures": [
                "0x3a8764bc27e46ee1b09b79e07f39bc322cae541479250ccb65ac1407a82aa3a5",
                "0xb69f3799d12958112e9fdd3d70545ecde15a5fa542e7b5731e7a5b288a3d2891",
            ],
        },
        {
            "id": "hylo-e11", "source": "0x22280A2c4E20d3C70b934Dc37f38E5359cB2e138",
            "target": "0x0000000000bbF5c5Fd284e657F01Bd000933C96D",
            "asset": "ETH", "chain": "ethereum", "amount": 1428.02, "tx_count": 1,
            "label": "13:07 UTC deposit -> 1,428.02 dETH mint",
            "signatures": ["0x80d7ae0493063c06a46f91b92690c9fb35c3c03f9388da9af028994394b3baf6"],
        },
        {
            "id": "hylo-e12", "source": "GzyhwK4y7EKPEevAMc2TEpgi1Y3znwj14FUzkHmCMiNP",
            "target": "7FLVBYpdyw8oXjzRSjAGKwfzumE5GjY6y9WM5xqMFoXE",
            "asset": "MEMO", "chain": "solana", "amount": 0.0, "tx_count": 1, "slot": 480452225,
            "label": "10% white-hat bounty memo (Squads v4)",
            "signatures": ["RmJ5AgSZvZArboS8oSzopDXuQF3QsaLDdL4hdJwJ2zx5kJDvc2a747N4NKNLWqNz1GiyPgMGfapdMBZwEfz4T2b"],
        },
        {
            "id": "hylo-e13", "source": "0x076E97cBbb0833cfc0Be4c859cce86860fA6b4A3",
            "target": "0x151355702244245a88d00ae2ce6c9d2d1d6b31ae",
            "asset": "ETH", "chain": "ethereum", "amount": 0.000000001, "tx_count": 2, "poisoning": True,
            "label": "POISONING SPAM (1e-9 ETH decoy)",
            "signatures": ["0x9e00fe605d17426e7e96bfa545f472e8eb75f53521fc9b1a4c7105b933a8ec06"],
        },
    ]

    nodes = compute_node_markers(nodes_raw, edges)
    memos = [
        {
            "title": "Loss vs Net Profit Distinction",
            "text": "9,863,670 hyUSD burned from Hylo Earn Pool != attacker profit. Breakdown: ~$5.19M attacker net profit, $2.68M retained protocol fees, $1.61M extra value to hyloSOL holders, ~$380K execution fees/slippage.",
            "x": 40, "y": -230,
        },
        {
            "title": "Lean 4 & Cross-Chain Verification",
            "text": "Solana exploit receipts pass Lean 4 native lamport reconciliation. Mayan Swift V2 order SWIFT_V2_0x32a4c0c3… cryptographically links 7FLVBYpd… (Solana slot 480368570) -> 0x151355… (ETH tx 0x776d8970…). ETH consolidation sums exactly: 10 + 1,000 + 3,159.3647 = 4,169.3647 ETH.",
            "x": 420, "y": -230,
        },
    ]
    items = [
        {"kind": "trace", "title": "Step 1 Prime (Kamino + Sanctum Stake Pool)", "key": "4dmEz8gnRSzfTBxCioZ7c1jwsA4jVkNqpgNGUPWJkQ2uxcpBhxTUtfmVg5a5dBg43xLJBhiLFCogD7XaeqRzzBtN", "note": "Slot 480366615 · Lean 4 reconciled"},
        {"kind": "trace", "title": "Step 2 Donation + AbsorbLoss Loop", "key": "2WqFMpXzFYpkFyEaimmNz9ZCEhwP5swWQWt63Zs3ftkbvud6BM8XQehZ3a6yVjTrXCD3Vhi4ipgR39QcQQmjtXsk", "note": "Slot 480366615 · Kamino + Solend + HYEXCH + HysTab"},
        {"kind": "bridge", "title": "Mayan Swift V2 Cross-Chain Fill (1,109.889 SOL -> 43.8884 ETH)", "key": "4Q8YuFG241guzDtcq96V61Z959guNa68e2MKPCytjeRPQ6sC8Q9D2S7Y63ywKBbaJvEJeqBtZx6oJfzcnnxBcsWw", "note": "Fulfilled @ 0x776d8970358406487ffb27137a017b64bfea2e1ffc1b3f08a8d892543b47ccdb"},
        {"kind": "bridge", "title": "Relay Depository Sample Fill (1,221.96 SOL)", "key": "53PUP3rzwMNWLpq536fYmgHn9hR7PQx62o9nzc4iXhQ1edgkDBUf19f9fqPcGCG8Mvh9uUvx6TYjtwtKbWuGf4ga", "note": "Anchor deposit_native id 0x12827106ab20b686e6ee3643bccfbefb9dfb5851c4c38a8860ec18fed83ec991"},
        {"kind": "trace", "title": "Hylo Squads 10% White-Hat Bounty Memo", "key": "RmJ5AgSZvZArboS8oSzopDXuQF3QsaLDdL4hdJwJ2zx5kJDvc2a747N4NKNLWqNz1GiyPgMGfapdMBZwEfz4T2b", "note": "Slot 480452225 · Confirmed upgrade authority GzyhwK4y…"},
        {"kind": "multichain", "title": "Dec 12 ETH Breakout Deposit (1,428.02 ETH -> dETH)", "key": "0x80d7ae0493063c06a46f91b92690c9fb35c3c03f9388da9af028994394b3baf6", "note": "Block 26614350 · 2026-12-12T13:07:35Z"},
    ]
    for it in items:
        it["sha256"] = sha256(json.dumps(it, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    return {
        "id": "case-hylo-exploit-2026-12",
        "title": "Hylo Earn Pool Exploit · Dec 11-12, 2026 ($9.86M hyUSD Burned / 4,169.36 ETH Bridged)",
        "summary": (
            "Cross-chain forensic map of the Dec 11, 2026 Hylo flash-loan exploit on Solana (attacker 7FLVBYpd… -> "
            "36 Relay fills + 1 Mayan fill -> ETH collector 0x151355… -> ETH principal 0x076E85… -> Dec 12 breakout 0x22280A… "
            "-> Adapter 0x0000…C96D). Includes verified address-poisoning traps and Hylo Squads 10% white-hat bounty memo."
        ),
        "status": "monitoring",
        "created_at": "2026-12-12T16:30:00+00:00",
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "graph": {"nodes": nodes, "edges": edges, "memos": memos},
        "items": items,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hylo", action="store_true", help="Print built Hylo Exploit case JSON")
    parser.add_argument("--canvas", action="store_true", help="Export Obsidian JSON Canvas v1.0")
    parser.add_argument("--mermaid", action="store_true", help="Export Mermaid flowchart")
    args = parser.parse_args()
    case = build_hylo_case()
    if args.canvas:
        print(json.dumps(export_obsidian_canvas(case), indent=2))
    elif args.mermaid:
        print(export_mermaid(case))
    else:
        print(json.dumps(case, indent=2))
