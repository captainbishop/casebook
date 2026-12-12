"""Compare investigation skills with finalized evidence or a proof verdict supplied."""

import json


SUPPLIED_CASES = (
    "stake-pool-exit",
    "stake-pool-reversed-chronology",
    "privacy-gross-net-and-fees",
    "privacy-two-proposed-exits",
)
ANSWER_PROMPT = (
    'Use the supplied records and instruction definitions. Return one JSON object {"answer": {...}}. '
    "Use exact integers in atomic units and leave a claimed link unresolved when evidence is insufficient."
)


def compact(value):
    return json.dumps(value, separators=(",", ":"))


def evidence_message(case, fixture):
    gold = fixture["expected"][case["id"]]
    tools = {"receipt": fixture["receipts"], "protocol": fixture["references"], "history": fixture["histories"]}
    records = [{"tool": tool, "key": key, "record": tools[tool][key]} for tool, key in gold["reads"]]
    for signature in gold.get("status_of", []):
        receipt = fixture["receipts"][signature]
        records.append({"tool": "status", "key": signature, "record": {
            "slot": receipt["slot"], "success": receipt["success"], "commitment": "finalized",
        }})
    return "\nSeed: " + compact(case["seed"]) + "\nFinalized records and published references: " + compact(records)


def diagnostic_cases(fixture, verify):
    cases = {case["id"]: case for case in fixture["cases"]}
    system = {"role": "system", "content": ANSWER_PROMPT}
    jobs = []
    for case_id in SUPPLIED_CASES:
        case = cases[case_id]
        jobs.append({"id": case_id, "condition": "supplied_evidence", "messages": [
            system, {"role": "user", "content": case["task"] + evidence_message(case, fixture)},
        ], "expected": fixture["expected"][case_id]["facts"]})

    case = cases["privacy-gross-net-and-fees"]
    signature = case["seed"]["signature"]
    receipt = fixture["receipts"][signature]
    balances = receipt["lamport_balances_by_instruction_account_index"]
    recipient_credit = balances["7"]["after"] - balances["7"]["before"]
    gross_debit = balances["5"]["before"] - balances["5"]["after"]
    for status, amount, decision in (("contradicted", gross_debit, "reject"), ("verified", recipient_credit, "accept")):
        claim = {"kind": "balance_delta", "signature": signature, "account": "7", "value": amount}
        verdict = verify(claim, {signature: receipt})
        if verdict.get("status") != status or verdict.get("checker") != "Lean 4":
            raise RuntimeError(f"The Lean control for a {status} credit claim failed.")
        prompt = (
            f"An analyst claims the recipient was credited {amount} lamports. Use the Lean verdict and "
            "receipt to accept or reject that claim. Answer with decision (accept or reject), "
            "recipient_credit and gross_pool_debit in lamports."
            + evidence_message(case, fixture) + "\nLean verdict: " + compact(verdict)
        )
        jobs.append({"id": f"credit-claim-{status}", "condition": "supplied_proof", "control": verdict,
                     "messages": [system, {"role": "user", "content": prompt}], "expected": {
                         "decision": decision, "recipient_credit": recipient_credit, "gross_pool_debit": gross_debit,
                     }})
    return jobs


def decode_object(text):
    try:
        obj = json.loads(text)
    except (json.JSONDecodeError, RecursionError):
        return {}
    return obj if isinstance(obj, dict) else {}


def score_diagnostic(case, raw):
    final = raw.rsplit("</think>", 1)[-1].strip()
    lines = final.splitlines()
    fence = chr(96) * 3
    if len(lines) >= 3 and lines[0].lower().strip() in (fence, fence + "json") and lines[-1].strip() == fence:
        final = "\n".join(lines[1:-1])
    direct = decode_object(final)
    strict = set(direct) == {"answer"} and isinstance(direct["answer"], dict)
    if strict:
        answer, form = direct["answer"], "answer"
    elif direct.keys() & case["expected"].keys():
        answer, form = direct, "unwrapped"
    else:
        _, brace, payload = final.partition("{")
        tail = decode_object((brace + payload).removesuffix(fence).strip()) if brace else {}
        answer = tail.get("answer", tail)
        answer = answer if isinstance(answer, dict) else {}
        form = "recovered" if answer.keys() & case["expected"].keys() else "invalid"
    checks = {field: type(answer.get(field)) is type(value) and answer[field] == value
              for field, value in case["expected"].items()}
    return {"case": case["id"], "condition": case["condition"], "format": form, "checks": checks,
            "facts_correct": all(checks.values()), "correct": strict and all(checks.values()), "raw": raw}


def summarize_diagnostics(rows):
    summary = {}
    for condition in ("supplied_evidence", "supplied_proof"):
        group = [row for row in rows if row["condition"] == condition]
        summary[condition] = {
            "cases_run": len(group),
            "facts_correct": sum(row["facts_correct"] for row in group),
            "correct": sum(row["correct"] for row in group),
            "fields_correct": sum(sum(row["checks"].values()) for row in group),
            "fields_total": sum(len(row["checks"]) for row in group),
        }
    return summary
