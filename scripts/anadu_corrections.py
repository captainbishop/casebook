"""Collect verified continuations from a model's attempts on practice cases."""

import json


OPTIONS = {"recover_reads": True, "repair_replies": True, "grounded": True}


def investigate(benchmark, fixture, case, choose, verify):
    trial = benchmark["exercise"](case, choose, fixture, verify, **OPTIONS)
    return benchmark["grade"](trial, fixture["expected"][case["id"]])


def annotate_correction(benchmark, fixture, case, failed, verify, *, proof_request=None):
    gold = fixture["expected"][case["id"]]
    required = [tuple(read) for read in gold["reads"]]
    required += [("status", signature) for signature in gold.get("status_of", [])]
    allowed = set(required) | {("receipt", key) for tool, key in required if tool == "status"}
    trace = failed["trace"]
    for index, step in enumerate(trace):
        if "tool" in step and ("found" in step and (
            not step["found"] or step.get("cached") or (step["tool"], step["key"]) not in allowed
        )):
            prefix, rejected, kind = trace[:index + 1], None, "tool_choice"
            break
    else:
        if failed["correct"] or not trace or "raw" not in trace[-1]:
            return None
        rejected = trace[-1]["raw"].rsplit("</think>", 1)[-1].strip()
        if not rejected:
            return None
        prefix, kind = trace[:-1], "conclusion" if failed["answer"] is not None else "response"

    reads = {(step["tool"], step["key"]) for step in prefix if step.get("found")}
    missing = [
        (tool, key) for tool, key in required
        if (tool, key) not in reads and not (tool == "status" and ("receipt", key) in reads)
    ]
    required_proof = gold.get("required_proof")
    has_proof = required_proof and any(
        step.get("proof", {}).get("status") == "verified" and step["proof"].get("checker") == "Lean 4"
        and all(step["proof"].get(field) == required_proof[field] for field in ("kind", "evidence"))
        for step in prefix
    )
    correct_answer = json.dumps({"answer": gold["facts"]})
    continuation = [json.dumps({"tool": tool, "key": key}) for tool, key in missing]
    if required_proof and not has_proof:
        if proof_request is None:
            return None
        continuation.append(json.dumps({"verify": proof_request}))
    continuation.append(correct_answer)
    replies = iter([step["raw"] for step in prefix] + continuation)
    context = []
    intervention = None
    turn = 0

    def choose(messages):
        nonlocal intervention, turn
        context[:] = messages
        if turn == len(prefix):
            intervention = len(context)
        turn += 1
        return next(replies)

    verified = investigate(benchmark, fixture, case, choose, verify)
    if not verified["correct"] or intervention is None:
        return None
    if any(step.get("status") == "unavailable" for step in (row.get("proof", {}) for row in verified["trace"])):
        return None
    if rejected is not None:
        context[intervention:intervention] = [
            {"role": "assistant", "content": rejected},
            {"role": "user", "content": "Check the requested fields against the observed receipt and its instruction layout. "
                                       "Continue with one JSON read or a corrected answer."},
        ]
        intervention += 2
    context.append({"role": "assistant", "content": correct_answer})
    if any(marker in message["content"] for message in context
           for marker in ("<|im_start|>", "<|im_end|>", "<think>", "</think>")):
        return None
    masked = [index for index, message in enumerate(context[:intervention]) if message["role"] == "assistant"]
    return {"id": f"{case['id']}-correction", "messages": context, "masked_assistant_turns": masked,
            "correction_kind": kind}


def summarize(fixture, trials):
    role_checks = []
    for row in trials:
        gold = fixture["expected"][row["case"]]
        roles = gold.get("roles", [role for role in ("pool", "reserve", "sol_account", "share_mint")
                                   if role in gold["facts"]])
        role_checks.extend(row["checks"][role] for role in roles)
    return {
        "cases": len(trials),
        "passed": sum(row["correct"] for row in trials),
        "required_evidence": sum(row["checks"]["required_reads"] for row in trials),
        "account_roles_correct": sum(role_checks),
        "account_roles_total": len(role_checks),
        "instruction_paths_correct": sum(row["checks"].get("action_path", row["checks"].get("program_path", False))
                                         for row in trials),
        "instruction_paths_total": sum("action_path" in row["checks"] or "program_path" in row["checks"] for row in trials),
        "cases_with_verified_lean": sum(any(step.get("proof", {}).get("status") == "verified"
                                           and step["proof"].get("checker") == "Lean 4" for step in row["trace"])
                                         for row in trials),
        "invalid_read_keys": sum(step.get("invalid_key", False) for row in trials for step in row["trace"]),
        "cached_reads": sum(step.get("cached", False) for row in trials for step in row["trace"]),
        "read_budget_exhausted": sum(any(step.get("error") == "Tool budget exhausted." for step in row["trace"])
                                     for row in trials),
        "context_exceeded": sum(row["status"] == "context_limit" for row in trials),
    }
