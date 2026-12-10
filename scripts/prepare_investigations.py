"""Rebuild receipt-grounded instruction, transfer and evidence-limit questions."""

import argparse
from collections import Counter, defaultdict
import gzip
import hashlib
import json
from pathlib import Path

from evidence import B58, KLEND, ORCA, ROOT, SPL_PROGRAMS, SYSTEM, parse_receipt, rpc, valid_key


DEST = ROOT / "model" / "qwen4" / "investigations"
PILOT = ROOT / "model" / "fills.json.gz"
FORMAT = "solana-investigation-receipts/1"
ORCA_SOURCE = "https://github.com/orca-so/whirlpools/tree/044d08286c12eff1948b78f8cb692bb9e05ebdcd/ts-sdk/client/src/generated/instructions/"
KLEND_SOURCE = "https://github.com/Kamino-Finance/klend-sdk/blob/6a26d6f1b5afb29953ffd139ee8c0c4ca5f26ce6/src/idl/klend.json"
VENUE = {ORCA: "Orca Whirlpools", KLEND: "Kamino Lend"}
LP_CHANGE = {"increase_liquidity_v2", "increase_liquidity_by_token_amounts_v2", "decrease_liquidity_v2"}
POSITION_CHANGE = {"position_authority": 4, "position": 5, "whirlpool": 0}
LENDING_ROLES = {"owner": 0, "obligation": 1, "lending_market": 2}
LAYOUT = {
    "swap": {"token_authority": 1, "whirlpool": 2},
    "swap_v2": {"token_authority": 3, "whirlpool": 4},
    "open_position_with_token_extensions": {"funder": 0, "owner": 1, "position": 2, "position_mint": 3, "whirlpool": 5},
    **{method: POSITION_CHANGE for method in LP_CHANGE},
    "collect_fees_v2": {"whirlpool": 0, "position_authority": 1, "position": 2},
    "close_position_with_token_extensions": {"position_authority": 0, "receiver": 1, "position": 2},
    "borrow_obligation_liquidity_v2": {**LENDING_ROLES, "borrow_reserve": 4},
    "repay_obligation_liquidity_v2": {**LENDING_ROLES, "repay_reserve": 3},
    "deposit_reserve_liquidity_and_obligation_collateral_v2": {**LENDING_ROLES, "reserve": 4},
    "withdraw_obligation_collateral_and_redeem_reserve_collateral_v2": {**LENDING_ROLES, "withdraw_reserve": 4},
}
INSTRUCTION_GUIDE = (
    'Use only the two cards and the stated scope. Answer in JSON with "verdict" '
    '(supported, contradicted, or insufficient), "citations" (the IDs of the cards that establish '
    'the answer), "value" (the requested integer, or null if unknown), and a one-sentence "explanation". '
    'Keys are aliases within one receipt. An onchain role does not establish a person’s identity or motive.'
)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def ranked(value):
    return digest(("casebook-investigations-v1/" + value).encode())


def write_json(path, value):
    path.write_bytes((json.dumps(value, sort_keys=True, indent=2, ensure_ascii=True, allow_nan=False) + "\n").encode())


def write_lines(path, rows):
    path.write_bytes(b"".join(canonical(row) + b"\n" for row in rows))


def base58_bytes(encoded):
    number = 0
    for char in encoded:
        number = number * 58 + B58.index(char)
    return b"\0" * (len(encoded) - len(encoded.lstrip("1"))) + number.to_bytes((number.bit_length() + 7) // 8, "big")


def normalise(signature, raw, seeds, status):
    if not valid_key(signature, 64) or raw["transaction"]["signatures"][0] != signature:
        raise ValueError("Receipt signature does not match its lookup key.")
    if not status or status["confirmationStatus"] != "finalized" or status["slot"] != raw["slot"]:
        raise ValueError(f"Finality or slot mismatch for {signature}")
    record = parse_receipt(signature, raw)
    if status["err"] is not None or not record["success"]:
        raise ValueError(f"Only successful finalized receipts are eligible: {signature}")
    message = raw["transaction"]["message"]
    numbered = {str(i): x for i, x in enumerate(message["instructions"])}
    for group in raw["meta"].get("innerInstructions") or []:
        numbered.update({f"{group['index']}.{i}": x for i, x in enumerate(group["instructions"])})
    recognised = {x["path"]: x for x in record["actions"]}
    invocations = []
    for path, item in numbered.items():
        program = item.get("programId")
        if program not in VENUE:
            continue
        prefix = base58_bytes(item["data"])[:8].hex()
        action = recognised.get(path)
        method = action["instruction"] if action else None
        roles = {}
        if method:
            if prefix != hashlib.sha256(("global:" + method).encode()).digest()[:8].hex():
                raise ValueError(f"Discriminator differs at {signature}/{path}")
            roles = {name: item["accounts"][index] for name, index in LAYOUT[method].items()}
        invocations.append({"path": path, "program": program, "stack_height": item.get("stackHeight"),
                            "prefix_hex": prefix, "instruction": method, "roles": roles, "data_b58": item["data"]})
    transfers = []
    for transfer in record["transfers"]:
        instruction = numbered[transfer["path"]]
        info = instruction["parsed"]["info"]
        multisig = info.get("multisigAuthority")
        transfers.append({**transfer, "atomic": str(transfer["atomic"]), "parsed_type": instruction["parsed"]["type"],
                          "stack_height": instruction.get("stackHeight"), "authority": transfer.get("authority") or multisig,
                          "multisig_authority": multisig, "multisig_signers": info.get("signers", [])})
    return {"signature": signature, "slot": record["slot"], "block_time": record["time"], "status": "finalized",
            "err": None, "fee_payer": record["fee_payer"], "signers": record["signers"], "seed_programs": sorted(seeds),
            "raw_rpc_result_sha256": digest(canonical(raw)), "source": record["source"],
            "invocations": invocations, "transfers": transfers}


def original_pilot():
    with gzip.open(PILOT, "rt", encoding="utf-8") as f:
        rows = [r for tape in json.load(f)["tapes"] for r in tape["records"]]
    return {r["signature"] for r in rows if r["signature"]}, {r["actor"] for r in rows if r["actor"]}


def freeze(paths, pilot_sigs, pilot_actors):
    records, seeds = {}, defaultdict(set)
    inputs = []
    for path in paths:
        items = json.loads(path.read_bytes())
        inputs.append({"lookup_results": len(items), "canonical_sha256": digest(canonical(items))})
        for sig, item in items.items():
            if sig in records and records[sig] != item["receipt"]:
                raise ValueError("Conflicting result for " + sig)
            records[sig] = item["receipt"]
            seeds[sig].add(item["seed_program"])
    ordered = sorted(records)
    if not 0 < len(ordered) <= 256:
        raise ValueError("Import between 1 and 256 distinct receipts per frozen collection.")
    statuses = rpc("getSignatureStatuses", [ordered, {"searchTransactionHistory": True}])["value"]
    if len(statuses) != len(ordered):
        raise ValueError("Incomplete finality response.")
    retained, excluded = [], []
    for sig, status in zip(ordered, statuses):
        receipt = normalise(sig, records[sig], seeds[sig], status)
        reasons = []
        if sig in pilot_sigs:
            reasons.append("original pilot signature")
        if receipt["fee_payer"] in pilot_actors:
            reasons.append("fee payer was an original pilot actor")
        if reasons:
            excluded.append({"signature": sig, "reasons": reasons})
        else:
            retained.append(receipt)
    return {"format": FORMAT, "inputs": inputs, "candidate_receipts": len(ordered),
            "excluded": excluded, "receipts": retained}


def actions(r):
    return [i for i in r["invocations"] if i["instruction"]]


def stratum(r):
    methods = {x["instruction"] for x in actions(r)}
    if "decrease_liquidity_v2" in methods:
        return "orca_lp_exit"
    if methods & LP_CHANGE:
        return "orca_lp_entry"
    if "borrow_obligation_liquidity_v2" in methods:
        return "kamino_borrow"
    if any(i["program"] == KLEND for i in actions(r)):
        return "kamino_other_decoded"
    if methods:
        return "orca_swap"
    return "no_registry_match"


def assign_splits(receipts):
    priority = ["orca_lp_exit", "orca_lp_entry", "kamino_borrow", "kamino_other_decoded", "orca_swap", "no_registry_match"]
    payer_classes = defaultdict(set)
    for r in receipts:
        payer_classes[r["fee_payer"]].add(stratum(r))
    buckets = defaultdict(list)
    for payer, tags in payer_classes.items():
        buckets[min(tags, key=priority.index)].append(payer)
    held = set()
    for group in buckets.values():
        count = max(1, round(len(group) / 3)) if len(group) > 1 else 0
        held.update(sorted(group, key=ranked)[:count])
    return {r["signature"]: ("evaluation" if r["fee_payer"] in held else "train") for r in receipts}


def question(r, family, cards, claim, verdict, citations, value, explanation):
    case_id = f"investigation/{r['signature']}/{family}"
    ids = ["E1", "E2"] if int(ranked(case_id)[0], 16) % 2 else ["E2", "E1"]
    body = [f"One finalized Solana receipt, slot {r['slot']}."]
    for tag, card in sorted(zip(ids, cards)):
        body.append(f"{tag} {card}")
    body.append(claim)
    return {"id": case_id, "family": family,
            "messages": [{"role": "system", "content": INSTRUCTION_GUIDE}, {"role": "user", "content": "\n".join(body)}],
            "expected": {"verdict": verdict, "citations": sorted(ids[i] for i in citations),
                         "value": value, "explanation": explanation}}


def judgment(truth):
    return "supported" if truth else "contradicted"


def discriminator_question(r):
    venue = r["seed_programs"][0]
    calls = [i for i in r["invocations"] if i["program"] == venue]
    if venue == KLEND:
        method = "borrow_obligation_liquidity_v2"
    elif stratum(r) == "orca_lp_exit":
        method = "decrease_liquidity_v2"
    else:
        method = next((i["instruction"] for i in calls if i["instruction"] in LP_CHANGE), "increase_liquidity_v2")
    prefix = hashlib.sha256(("global:" + method).encode()).digest()[:8].hex()
    matches = sum(i["prefix_hex"] == prefix for i in calls)
    proof = ", ".join(f"{i['path']}={i['prefix_hex']}" for i in calls) or "none"
    cards = [f"For {VENUE[venue]}, the transaction's paths and eight-byte tags were {proof}.",
             f"For that program the ABI tag for {method} is {prefix}."]
    return question(r, "discriminator-match", cards, "At least one listed path used this exact method. Give the number of matching paths.",
                    judgment(matches > 0), [0, 1], matches, f"The tag for {method} occurs at {matches} of the listed paths for that program.")


def aliases(r):
    keys = {r["fee_payer"], *r["signers"]}
    for a in actions(r):
        keys.update(a["roles"].values())
    return {account: f"K{i}" for i, account in enumerate(sorted(keys, key=lambda key: ranked(r["signature"] + key)), 1)}


def flow_question(r):
    by_asset_account = defaultdict(list)
    for row in r["transfers"]:
        if row["asset"] and row["atomic"].isdigit():
            for key in {row["source"], row["destination"]}:
                by_asset_account[(row["asset"], key)].append(row)
    def priority(pair):
        _, key = pair
        rows = by_asset_account[pair]
        both = any(t["source"] == key for t in rows) and any(t["destination"] == key for t in rows)
        return (-int(both), -len(rows), ranked(r["signature"] + "".join(pair)))
    for mint, key in sorted(by_asset_account, key=priority):
        rows = by_asset_account[(mint, key)]
        incoming = [t for t in rows if t["destination"] == key]
        outgoing = [t for t in rows if t["source"] == key]
        net = sum(int(t["atomic"]) for t in incoming) - sum(int(t["atomic"]) for t in outgoing)
        if abs(net) >= 2 ** 53:
            continue
        def list_amounts(leg):
            return ", ".join(f"{t['path']}={t['atomic']}" for t in leg) or "none"
        asset = "native SOL in lamports" if mint == "SOL" else f"mint {mint} in atomic units"
        cards = [f"Transfers into account A for {asset}, path=nominal amount: {list_amounts(incoming)}.",
                 f"Transfers out of the same account and asset: {list_amounts(outgoing)}."]
        claim = "Across these listed transfers, more units entered A than left. Give incoming minus outgoing in nominal units."
        return question(r, "transfer-net", cards, claim, judgment(net > 0), [0, 1], net,
                        f"Incoming {sum(int(t['atomic']) for t in incoming)} minus outgoing {sum(int(t['atomic']) for t in outgoing)} gives {net} nominal units.")
    raise ValueError("No exact and representable transfer exercise for " + r["signature"])


def role_question(r, names):
    role = {"orca_lp_exit": "position_authority", "orca_lp_entry": "position_authority", "orca_swap": "token_authority"}.get(stratum(r), "owner")
    selected = [a for a in actions(r) if role in a["roles"]]
    if not selected:
        return None
    payer = r["fee_payer"]
    rows = ", ".join(f"{a['path']}={names[a['roles'][role]]}" for a in selected)
    methods = ", ".join(dict.fromkeys(a["instruction"] for a in selected))
    count = sum(a["roles"][role] == payer for a in selected)
    claims_all = int(ranked(r["signature"] + role)[0], 16) % 2 == 0
    claim = ("All listed instructions" if claims_all else "No listed instructions") + f" name the fee payer as {role}. Give the number of matching instruction paths."
    return question(r, "instruction-role", [f"The fee payer was {names[payer]}.", f"For {methods}, the ABI field {role} at each path was {rows}."],
                    claim, judgment(count == (len(selected) if claims_all else 0)), [0, 1], count,
                    f"Comparing {names[payer]} with each {role} field gives {count} matching paths out of {len(selected)}.")


def protocol_question(r, names):
    decoded = actions(r)
    group = stratum(r)
    if group.startswith("orca_lp"):
        changes = [a for a in decoded if a["instruction"] in LP_CHANGE]
        lifecycle = [a for a in decoded if a["instruction"].startswith(("open_", "close_"))]
        def describe(rows):
            return ", ".join(f"{a['path']} {a['instruction']} position {names[a['roles']['position']]}" for a in rows)
        common = {a["roles"]["position"] for a in changes} & {a["roles"]["position"] for a in lifecycle}
        is_entry = group == "orca_lp_entry"
        claim = "The receipt opens and adds liquidity to the same position. Give the count of distinct position accounts common to the lifecycle and liquidity instructions, whichever direction they show."
        action = "opening and adding liquidity" if is_entry else "removing liquidity and closing"
        return question(r, "orca-lp-lifecycle", [describe(lifecycle), describe(changes)], claim, judgment(bool(common) and is_entry), [0, 1], len(common),
                        f"The instruction paths show {action} for {len(common)} common position account.")
    if group.startswith("kamino"):
        debt = [a for a in decoded if a["instruction"].startswith(("borrow_", "repay_"))]
        collateral = [a for a in decoded if a["instruction"].startswith(("deposit_", "withdraw_"))]
        def describe(rows):
            return ", ".join(f"{a['path']} {a['instruction']} obligation {names[a['roles']['obligation']]}" for a in rows) or "none"
        net = len(debt) - len(collateral)
        return question(r, "kamino-debt-collateral", ["Matched borrow/repay paths: " + describe(debt), "Matched deposit/withdraw paths: " + describe(collateral)],
                        "There were more debt-side than collateral-side instruction paths. Give debt count minus collateral count, regardless of asset amounts.",
                        judgment(net > 0), [0, 1], net, f"The scoped counts are {len(debt)} debt-side and {len(collateral)} collateral-side paths, a difference of {net}.")
    if group == "no_registry_match":
        methods = ", ".join(sorted({VENUE[i["program"]] for i in r["invocations"]}))
        if not methods:
            raise ValueError("Expected a protocol invocation for the decoder coverage exercise.")
        calls = ", ".join(f"{i['path']}={i['prefix_hex']}" for i in r["invocations"])
        return question(r, "unresolved-invocation", [f"{methods} executed at path=discriminator {calls}.",
                        "The published decoder subset matched none of those tags. Instruction meanings outside that subset and the user's portfolio were not supplied."],
                        "The program appearance establishes a newly opened user position. Give the number of new positions if established.",
                        "insufficient", [1], None, "The unmatched tags leave position-opening behavior unresolved.")
    return None


def scope_question(r):
    if stratum(r) == "no_registry_match":
        return None
    transfer = next((t for t in r["transfers"] if t["source"] != t["destination"]), None)
    if not transfer:
        return None
    ownership = int(ranked(r["signature"] + "/scope")[0], 16) % 2 == 0
    if ownership:
        return question(r, "control-limit", [f"At path {transfer['path']} a parsed transfer moved units between distinct accounts.",
                        "The available record contains account and instruction roles. It carries no authenticated assertion about common control of the two accounts."],
                        "One beneficial owner controls both accounts. Give the number of distinct beneficial owners if known.",
                        "insufficient", [1], None, "Recorded authority and transfer roles do not resolve beneficial ownership.")
    return question(r, "intent-limit", [f"At path {transfer['path']}, the receipt records a transfer of {transfer['atomic']} nominal atomic units.",
                    "The evidence contains transaction execution fields. No statement of the sender's purpose or plan accompanies them."],
                    "The sender acted to hedge a separate holding. Give the number of documented hedging decisions if established.",
                    "insufficient", [1], None, "The execution record does not establish a hedging motive.")


def files_for(corpus):
    receipts = corpus["receipts"]
    split = assign_splits(receipts)
    bins = {"train": [], "evaluation": []}
    mapping = {}
    for r in sorted(receipts, key=lambda item: item["signature"]):
        name = aliases(r)
        cases = [flow_question(r), discriminator_question(r), role_question(r, name), protocol_question(r, name), scope_question(r)]
        chosen = [case for case in cases if case]
        bins[split[r["signature"]]].extend(chosen)
        mapping[r["signature"]] = {"split": split[r["signature"]], "stratum": stratum(r), "families": [c["family"] for c in chosen]}
    for group in bins.values():
        group.sort(key=lambda case: ranked(case["id"]))
    return bins, mapping


def build(corpus, dest):
    if corpus["format"] != FORMAT:
        raise ValueError("Unsupported corpus format.")
    receipts = corpus["receipts"]
    pilot_sigs, pilot_actors = original_pilot()
    signatures = {r["signature"] for r in receipts}
    payers = {r["fee_payer"] for r in receipts}
    if len(signatures) != len(receipts) or signatures & pilot_sigs or payers & pilot_actors:
        raise ValueError("Duplicate signature or overlap with the market pilot.")
    bins, mapping = files_for(corpus)
    train, evaluation = bins["train"], bins["evaluation"]
    write_json(dest / "corpus.json", corpus)
    write_lines(dest / "train.jsonl", ({"messages": [*c["messages"], {"role": "assistant", "content": canonical(c["expected"]).decode()}]} for c in train))
    write_lines(dest / "questions.jsonl", ({"id": c["id"], "messages": c["messages"]} for c in evaluation))
    write_lines(dest / "answer-key.jsonl", ({"id": c["id"], **c["expected"]} for c in evaluation))
    metrics = {}
    for name, cases in bins.items():
        rows = [r for r in receipts if mapping[r["signature"]]["split"] == name]
        metrics[name] = {"receipts": len(rows), "fee_payers": len({r["fee_payer"] for r in rows}), "questions": len(cases),
                         "transaction_signers": len({s for r in rows for s in r["signers"]}),
                         "receipt_strata": Counter(stratum(r) for r in rows), "question_families": Counter(c["family"] for c in cases),
                         "verdicts": Counter(c["expected"]["verdict"] for c in cases), "parsed_transfers": sum(len(r["transfers"]) for r in rows),
                         "matched_instructions": Counter(a["instruction"] for r in rows for a in actions(r))}
    def accounts(part, field):
        return {account for r in receipts if mapping[r["signature"]]["split"] == part for account in r[field]}
    manifest = {
        "format": FORMAT, "source": "Solana mainnet-beta", "rpc": "https://api.mainnet-beta.solana.com",
        "receipt_query": {"method": "getTransaction", "encoding": "jsonParsed", "commitment": "finalized", "maxSupportedTransactionVersion": 1},
        "finality_check": "getSignatureStatuses with searchTransactionHistory=true, matching slot, finalized, err=null.",
        "sampling": "Protocol-address history windows on 2026-12-10 and targeted Orca position-account lookups on 2026-09-26 and 2026-12-10. Convenience sample.",
        "decoder_sources": {ORCA: ORCA_SOURCE, KLEND: KLEND_SOURCE, "system": SYSTEM, "spl_program_ids": sorted(SPL_PROGRAMS),
                            "rpc_jsonParsed": "https://solana.com/docs/rpc/json-structures", "role_indices_zero_based": LAYOUT},
        "proof": "Each corpus row includes the canonical sorted compact UTF-8 JSON SHA-256 of the original getTransaction result. Target program calls preserve raw base58 data, discriminator and path. Unmatched calls retain null instruction.",
        "split_policy": "Fee-payer groups stay intact. One third of fee payers per primary stratum, rounded, are held out where the stratum has multiple groups. Stable SHA-256 ordering selects groups.",
        "original_pilot": {"unique_signatures": len(pilot_sigs), "distinct_reported_actor_keys": len(pilot_actors),
                           "retained_signature_overlap": len(signatures & pilot_sigs), "retained_payer_to_actor_overlap": len(payers & pilot_actors),
                           "fill_artifact_sha256": digest(PILOT.read_bytes())},
        "candidate_receipts": corpus["candidate_receipts"], "excluded": corpus["excluded"], "receipts": len(receipts), "fee_payers": len(payers),
        "distinct_transaction_signers": len({s for r in receipts for s in r["signers"]}),
        "receipts_by_examples_reusing_receipt": Counter(len(v["families"]) for v in mapping.values()),
        "additional_signer_overlap_across_splits": sorted(accounts("train", "signers") & accounts("evaluation", "signers")),
        "instruction_matches": sum(len(actions(r)) for r in receipts), "unmatched_target_calls": sum(len(r["invocations"]) - len(actions(r)) for r in receipts),
        "parsed_transfers": sum(len(r["transfers"]) for r in receipts), "splits": metrics, "receipt_index": mapping,
        "training_row_ids_in_file_order": [c["id"] for c in train],
        "limits": ["Fee payers and ABI roles are onchain keys. Other signers, shared programs, vaults and token mints can recur.",
                   "Examples reuse receipts within their assigned partition. Treat receipt and payer counts as independent sampling units, not question counts.",
                   "Transfers cover supported parsed instructions. A selected nominal transfer sum omits fees, mint/burn, withheld amounts and changes at other accounts.",
                   "Decoder coverage is a subset of each protocol. An unmatched discriminator or absence of a scoped match does not establish inactivity.",
                   "The public Kamino position snapshot was mutable and provides no receipt-time state. It is excluded from these labels.",
                   "Labels are deterministic assessments of public receipts. No training run, model quality, identities or intent are measured here."],
        "hashes": {file: digest((dest / file).read_bytes()) for file in ("corpus.json", "train.jsonl", "questions.jsonl", "answer-key.jsonl")},
    }
    write_json(dest / "manifest.json", manifest)
    print(f"{len(receipts)} receipts, {len(payers)} fee payers, {len(train)} training examples, {len(evaluation)} evaluation questions.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEST)
    parser.add_argument("--import-receipts", nargs="+", type=Path, help="Freeze original {signature: {seed_program, receipt}} RPC caches. Checks current finality.")
    parser.add_argument("--verify-rpc", action="store_true", help="Compare the frozen receipts with fresh finalized mainnet data before writing.")
    args = parser.parse_args()
    if args.output.resolve() == DEST.parent.resolve():
        parser.error("Choose a separate output directory to preserve the original market pilot.")
    if args.import_receipts:
        corpus = freeze(args.import_receipts, *original_pilot())
    else:
        corpus = json.loads((DEST / "corpus.json").read_bytes())
    if args.verify_rpc:
        rows = corpus["receipts"]
        statuses = rpc("getSignatureStatuses", [[r["signature"] for r in rows], {"searchTransactionHistory": True}])["value"]
        if len(statuses) != len(rows):
            raise ValueError("Incomplete finality response.")
        for r, state in zip(rows, statuses):
            sig = r["signature"]
            raw = rpc("getTransaction", [sig, {"encoding": "jsonParsed", "commitment": "finalized", "maxSupportedTransactionVersion": 1}])
            if not raw:
                raise ValueError("Finalized receipt unavailable: " + sig)
            if normalise(sig, raw, r["seed_programs"], state) != r:
                raise ValueError("RPC result or decoder output differs from the frozen receipt: " + sig)
    args.output.mkdir(exist_ok=True, parents=True)
    build(corpus, args.output)


if __name__ == "__main__":
    main()
