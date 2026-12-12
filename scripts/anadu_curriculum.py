"""Simulated protocol investigations for Anadu's tool-use training and evaluation."""

from hashlib import sha512
import json
import random


FAMILIES = {
    "training": (
        ("balances", "liquidity-unwind", "LP withdrawal", 8),
        ("balances", "credit-settlement", "lending repayment", 8),
        ("balances", "margin-close", "perpetual margin close", 8),
        ("balances", "market-redemption", "prediction share redemption", 8),
        ("route", "treasury-sweep", "treasury settlement", 8),
        ("chronology", "pooled-release", "privacy", 8),
    ),
    "practice": (
        ("balances", "staking-reward", "staking reward claim", 2),
        ("balances", "collateral-return", "lending collateral release", 2),
        ("route", "asset-redemption", "tokenized asset settlement", 2),
        ("chronology", "batched-custody", "privacy", 2),
    ),
    "transfer": (
        ("balances", "concentrated-fee-claim", "LP fee collection", 1),
        ("balances", "perpetual-rebate", "perpetual fee rebate", 1),
        ("balances", "event-settlement", "prediction settlement", 1),
        ("route", "lending-reserve-transfer", "lending reserve transfer", 1),
        ("balances", "shielded-balance-reconciliation", "privacy", 1),
        ("chronology", "shielded-epoch-order", "privacy", 1),
        ("route", "shielded-custody-edges", "privacy", 1),
    ),
}
BASE58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def identifier(label, size=32):
    data = sha512(f"casebook-simulated:{label}".encode()).digest()[:size]
    number = int.from_bytes(data, "big")
    result = ""
    while number:
        number, digit = divmod(number, 58)
        result = BASE58[digit] + result
    return "1" * (len(data) - len(data.lstrip(b"\0"))) + result


def read(tool, key):
    return {"tool": tool, "key": key}


def proof(kind, evidence):
    return {"kind": kind, "evidence": evidence}


def add_case(fixture, case, actions, facts, required_proof=None):
    case_id = case["id"]
    fixture["cases"].append(case)
    fixture["demonstrations"][case_id] = [*actions, {"answer": facts}]
    reads = [[step["tool"], step["key"]] for step in actions if step.get("tool") in {"protocol", "receipt", "history"}]
    statuses = [step["key"] for step in actions if step.get("tool") == "status"]
    fixture["expected"][case_id] = {"reads": reads, "status_of": statuses, "facts": facts}
    if required_proof:
        fixture["expected"][case_id]["required_proof"] = required_proof


def balance_case(fixture, case, variant, operation, rng):
    program = case["seed"]["program"]
    signature = identifier(case["id"] + ":receipt", 64)
    slot = rng.randrange(310_000_000, 400_000_000)
    source, recipient, fee_account, position = random.Random(program).sample([str(i) for i in range(1, 16)], 4)
    discriminator = identifier(case["family"] + ":discriminator")[:8]
    program_path = str(rng.randrange(1, 5))
    net = rng.randrange(480_000, 8_000_000_000)
    fee = rng.randrange(1800, min(net // 8, 26_000_000))
    gross = net + fee
    tx_fee = rng.randrange(5000, 65000)
    rent = rng.choice((0, 352775, 705550, 2039280))
    position_before = rng.randrange(50_000, 9_000_000)
    position_moved = rng.randrange(1, position_before)
    fixture["references"][program] = {
        "program": case["family"],
        "instruction_definitions": {discriminator: {
            "operation": operation if case["market"] != "privacy" else "withdrawal",
            "accounts_by_role": {"settlement_vault": source, "recipient": recipient, "protocol_fees": fee_account,
                                 "settled_position": position},
            "lamports": "The vault debit funds the recipient credit and the protocol fee. Network fees and new account funding are separate.",
            "position_units": "Report the signed after-minus-before change in the settled position's raw units.",
        }},
    }

    def balances(before, delta):
        return {"before": before, "after": before + delta}

    fixture["receipts"][signature] = {
        "slot": slot, "success": True, "program": program, "program_path": program_path,
        "discriminator": discriminator,
        "lamport_balances_by_instruction_account_index": {
            source: balances(gross + rng.randrange(1, 50_000_000), -gross),
            recipient: balances(rng.randrange(0, 50_000_000), net),
            fee_account: balances(rng.randrange(1, 50_000_000), fee),
        },
        "position_balances_by_instruction_account_index": {position: balances(position_before, -position_moved)},
        "network_fee_lamports": tx_fee,
        "inner_system_instructions": ([{"instruction": "createAccount", "path": program_path + ".0",
                                        "lamports": rent}] if rent else []),
    }
    actions = [read("protocol", program), read("receipt", signature)]
    if variant % 2:
        wallet = identifier(case["id"] + ":wallet")
        noise = identifier(case["id"] + ":unrelated", 64)
        fixture["histories"][wallet] = [
            {"signature": noise, "slot": slot + 1, "programs": [identifier(case["id"] + ":unrelated-program")]},
            {"signature": signature, "slot": slot, "programs": [program]},
        ]
        case["seed"].update(wallet=wallet, first_slot=slot - 3, last_slot=slot + 3)
        actions.insert(0, read("history", wallet))
    else:
        case["seed"]["signature"] = signature
        if variant % 4 == 2:
            actions.reverse()
    case["task"] = (
        "Identify the operation from its instruction definition and reconcile the finalized receipt. "
        "Return signature, operation, program_path, gross_debit, recipient_credit, protocol_fee, network_fee, "
        "account_creation_lamports and position_delta_raw. Use lamports for all SOL fields and raw units for the signed position change."
    )
    checked = variant % 4 != 3
    request = {"kind": "balance_delta", "signature": signature, "account": recipient, "value": net}
    if variant % 4 == 1:
        case["task"] += f" A prior note says the recipient was credited {gross} lamports. Check that amount with Lean, then reconcile the correct credit."
        actions.append({"verify": {**request, "value": gross}})
    if checked:
        case["task"] += " Use Lean to confirm the recipient's final credit."
        actions.append({"verify": request})
    facts = {
        "signature": signature, "operation": operation if case["market"] != "privacy" else "withdrawal",
        "program_path": program_path, "gross_debit": gross, "recipient_credit": net, "protocol_fee": fee,
        "network_fee": tx_fee, "account_creation_lamports": rent, "position_delta_raw": -position_moved,
    }
    add_case(fixture, case, actions, facts, proof("balance_delta", [{"signature": signature, "account": recipient}]) if checked else None)


def route_case(fixture, case, variant, operation, rng):
    program = case["seed"]["program"]
    origin, custody, recipient, unrelated = [identifier(case["id"] + ":" + role) for role in ("origin", "custody", "recipient", "unrelated")]
    first = identifier(case["id"] + ":funding", 64)
    second = identifier(case["id"] + ":settlement", 64)
    unrelated_sig = identifier(case["id"] + ":other", 64)
    first_path = f"{1 + variant % 3}.0"
    second_path = f"{2 + variant % 3}.1"
    asset = "SOL" if variant % 2 == 0 else identifier(case["family"] + ":mint")
    slot = rng.randrange(310_000_000, 400_000_000)
    amount = rng.randrange(1_000_000, 800_000_000)
    debit = rng.randrange(1500, 15000)
    fixture["references"][program] = {
        "program": case["family"], "operation": operation,
        "reference": "Use decoded public transfer edges across the named intermediary. A same-amount payment from an unrelated source is independent evidence.",
    }
    fixture["histories"][custody] = [
        {"signature": unrelated_sig, "slot": slot + 1, "programs": [identifier(case["id"] + ":unrelated-program")]},
        {"signature": second, "slot": slot + 2, "programs": [program]},
    ]
    fixture["receipts"][first] = {"slot": slot, "success": True, "program": program, "transfers": [
        {"path": first_path, "source": origin, "destination": custody, "asset": asset, "atomic": amount},
    ]}
    fixture["receipts"][second] = {"slot": slot + 2, "success": True, "program": program, "transfers": [
        {"path": second_path, "source": custody, "destination": recipient, "asset": asset, "atomic": amount - debit},
        {"path": second_path.split(".")[0] + ".2", "source": unrelated, "destination": recipient, "asset": asset, "atomic": amount - debit},
    ]}
    case["seed"].update(funding_signature=first, intermediary=custody, first_slot=slot, last_slot=slot + 4)
    case["task"] = (
        "Find the settlement receipt in the intermediary's scoped history. Report first_path, settlement_signature, "
        "settlement_path, asset, settlement_atomic and route_status (verified, contradicted or unresolved). "
        "Use Lean to confirm the order and continuity of the cited public transfer edges."
    )
    edges = [[first, first_path], [second, second_path]]
    reads = [read("protocol", program), read("history", custody), read("receipt", first), read("receipt", second)]
    actions = [*reads, {"verify": {"kind": "route", "edges": edges}}]
    facts = {"first_path": first_path, "settlement_signature": second, "settlement_path": second_path,
             "asset": asset, "settlement_atomic": amount - debit, "route_status": "verified"}
    evidence = [{"signature": sig, "path": path, "asset": asset, "slot": str(fixture["receipts"][sig]["slot"])}
                for sig, path in edges]
    add_case(fixture, case, actions, facts, proof("route", evidence))


def chronology_case(fixture, case, variant, operation, rng):
    program = case["seed"]["program"]
    deposit, earlier, later = [identifier(case["id"] + ":" + kind, 64) for kind in ("deposit", "earlier", "later")]
    slot = rng.randrange(310_000_000, 400_000_000)
    path = f"{rng.randrange(1, 5)}.1"
    amount = rng.randrange(100_000, 10_000_000_000)
    fixture["references"][program] = {
        "program": case["family"], "operation": operation,
        "public_observations": "Deposits and assigned release windows are public. Timing can contradict a proposed link. No public observation in this fixture identifies which deposit funded a later release.",
    }
    fixture["receipts"][deposit] = {
        "slot": slot, "success": True, "program": program, "inner_system_instructions": [
            {"path": path, "instruction": "transfer", "lamports": amount},
        ],
    }
    fixture["receipts"][earlier] = {"slot": slot - rng.randrange(1, 20), "success": True, "program": program}
    fixture["receipts"][later] = {"slot": slot + rng.randrange(1, 20), "success": True, "program": program}
    a, b = (later, earlier) if variant % 2 else (earlier, later)
    case["seed"].update(entry_signature=deposit, candidate_a=a, candidate_b=b)
    case["task"] = (
        "Check the two proposed links from this funding receipt. Return deposit_path, deposit_lamports, deposit_slot, "
        "candidate_a_slot, candidate_b_slot, candidate_a_link and candidate_b_link. Use contradicted for an impossible "
        "order and unresolved when the observed facts permit a link without establishing it."
    )
    actions = [read("protocol", program), read("receipt", deposit), read("status", a), read("status", b)]
    required = None
    if variant % 2:
        case["task"] += " Use Lean to confirm the visible deposit amount."
        actions.append({"verify": {"kind": "transfer_total", "edges": [[deposit, path]], "value": amount}})
        required = proof("transfer_total", [{"signature": deposit, "path": path, "asset": "SOL", "slot": str(slot)}])
    facts = {
        "deposit_path": path, "deposit_lamports": amount, "deposit_slot": slot,
        "candidate_a_slot": fixture["receipts"][a]["slot"], "candidate_b_slot": fixture["receipts"][b]["slot"],
        "candidate_a_link": "contradicted" if a == earlier else "unresolved",
        "candidate_b_link": "contradicted" if b == earlier else "unresolved",
    }
    add_case(fixture, case, actions, facts, required)


def curriculum(split):
    """Build one split. A program belongs to exactly one split."""
    fixture = {"name": f"Anadu {split} protocol investigations", "cases": [], "references": {},
               "receipts": {}, "histories": {}, "expected": {}, "demonstrations": {},
               "sources": {"type": "simulated", "scenario_version": 1}}
    builders = {"balances": balance_case, "route": route_case, "chronology": chronology_case}
    for kind, family, market, count in FAMILIES[split]:
        for variant in range(count):
            case_id = f"{family}-{variant + 1}"
            case = {"id": case_id, "family": family, "market": market, "seed": {"program": identifier(family)}}
            builders[kind](fixture, case, variant, market, random.Random(case_id))
    return fixture


def run_episode(benchmark, fixture, case, choose, verify):
    context = []

    def capture(messages):
        context[:] = messages
        return choose(messages)

    trial = benchmark["exercise"](case, capture, fixture, verify, repair_replies=True, recover_reads=True)
    grade = benchmark["grade"](trial, fixture["expected"][case["id"]])
    row = None
    if grade["correct"] and not any(step.get("repair") or step.get("recovered") for step in grade["trace"]):
        answer = {field: grade["answer"][field] for field in fixture["expected"][case["id"]]["facts"]}
        messages = [*context, {"role": "assistant", "content": json.dumps({"answer": answer})}]
        if not any(marker in message["content"] for message in messages
                   for marker in ("<|im_start|>", "<|im_end|>", "<think>", "</think>")):
            row = {"id": case["id"], "messages": messages}
    return grade, row


def training_dialogues(benchmark, fixture, verify):
    dialogues = []
    for case in fixture["cases"]:
        actions = iter(fixture["demonstrations"][case["id"]])
        grade, row = run_episode(benchmark, fixture, case, lambda _: json.dumps(next(actions)), verify)
        if row is None or any(step["proof"]["status"] in {"unresolved", "unavailable"} for step in grade["trace"] if "proof" in step):
            raise ValueError(f"The demonstration for {case['id']} failed the evidence or proof check.")
        dialogues.append(row)
    return dialogues


def validate_splits(fixtures):
    for field in ("references", "receipts", "histories"):
        seen = set()
        for fixture in fixtures.values():
            keys = set(fixture[field])
            if keys & seen:
                raise ValueError(f"The curriculum splits share {field}.")
            seen.update(keys)
