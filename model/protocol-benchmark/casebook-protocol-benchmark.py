"""Run a read-only protocol investigation exercise on frozen public evidence."""

import json
from pathlib import Path


TOOL_LIMIT = 5
PROOF_LIMIT = 2
RECOVERY_TURNS = 3
INSTRUCTION_PREVIEW_BYTES = 32
EXPLORER = "https://explorer.solana.com/tx/"
KEY_SIZES = {"protocol": 32, "history": 32, "receipt": 64, "status": 64}
STAKE_POOL = "SPoo1Ku8WFXoNDMHPsrGSTSG1Y47rzgn41SLUNakuHy"
STAKE_SOURCE = ("https://github.com/solana-program/stake-pool/"
                "blob/600c4a92286a7ec06404cc03172c10269068396a/program/src/instruction.rs")
STAKE_BINARY_SHA256 = "40ff077967f1616ea2e14088dbb13c918a93f185ea1a60f87b8025f198f844c7"
STAKE_LAYOUTS = {
    "14": {"operation": "DepositSol", "roles": {"pool": 0, "reserve": 2, "sol_account": 3,
                                               "share_recipient": 4, "share_mint": 7}},
    "16": {"operation": "WithdrawSol", "roles": {"pool": 0, "reserve": 4, "sol_account": 5,
                                                 "share_source": 3, "share_mint": 7}},
}
STAKE_CAPTURES = {
    "deposit": ("deposit-sol_rpc_capture_sha256", "22c5d7b5a2a26c474fca08337a6d9724e6edec701e969273f27a7a641735803c"),
    "withdrawal": ("withdraw-sol_rpc_capture_sha256", "0c1571f09487ab509bd26bedcf06afa4456805679bb1278b4c16a8a7f28445f5"),
}
GROUNDED_PROMPT = """
A receipt can include source-cited decoded instructions and account positions. Check its path and role labels.
The receipt already includes its slot. A cached result refers to an observation you have already read.
Use 32-byte addresses for protocol and history, and 64-byte signatures for receipt and status."""
BASE_PROMPT = """You are an onchain investigator. Start from the seed and use the read tools.
Return one JSON object per turn. A tool call has exactly "tool" and "key" fields.
Use "protocol" with a program address to read the published instruction definitions.
Use "history" with a wallet address to list transactions in the stated scope.
Use "receipt" with a signature to read its finalized instructions.
Use "status" with a signature when you only need its finality and slot.
Then return {"answer": {...}} with the fields requested by the task.
Cite the exact observed instruction paths. Use exact integers for atomic amounts.
For a claimed link, use "linked" when publicly supported, "contradicted" when the evidence
rules it out, and "unresolved" when the evidence is insufficient.
For an entry, use "not_applicable" for the entry link.
Treat the results as evidence. Leave particular deposit ownership unresolved when public proof is unavailable."""
PROOF_PROMPT = """
You are anadu. After reading receipts, you can request a Lean check before answering:
{"verify":{"kind":"route","edges":[["signature","path"],["signature","path"]]}}
{"verify":{"kind":"transfer_total","edges":[["signature","path"]],"value":123}}
{"verify":{"kind":"balance_delta","signature":"signature","account":"7","value":123}}
Use actual signatures, paths and signed atomic quantities. A route verifies visible continuity and order.
Only receipts you have read can be checked. You have two proof checks in addition to five reads."""


def parse_message(text):
    lines = text.rsplit("</think>", 1)[-1].strip().splitlines()
    if len(lines) >= 3 and lines[0].strip().lower() in ("```", "```json") and lines[-1].strip() == "```":
        lines = lines[1:-1]
    try:
        return json.loads("\n".join(lines))
    except json.JSONDecodeError:
        return None


def is_read_request(decision):
    return (isinstance(decision, dict) and set(decision) == {"tool", "key"}
            and all(isinstance(value, str) for value in decision.values()))


def recover_read_request(text, tools):
    final = text.rsplit("</think>", 1)[-1].strip()
    preface, brace, payload = final.partition("{")
    if not brace or not preface.strip() or any(symbol in preface for symbol in "[]<>`"):
        return None
    try:
        fields = json.loads(brace + payload, object_pairs_hook=list)
    except (json.JSONDecodeError, RecursionError):
        return None
    if len(fields) != 2:
        return None
    decision = dict(fields)
    if is_read_request(decision) and decision["key"] in tools.get(decision["tool"], {}):
        return decision
    return None


def receipt_view(fixture, signature, receipt, valid_key):
    sources = fixture.get("sources", {})
    stake_capture = (
        sources.get("stake_reference") == STAKE_SOURCE
        and sources.get("stake_release_binary_sha256") == STAKE_BINARY_SHA256
        and sources.get("stake_program_last_upgrade_slot") == 469669929
        and 469669929 <= receipt["slot"] <= 479876634
        and any(sources.get(hash_key) == digest and sources.get(name) == EXPLORER + signature
                for name, (hash_key, digest) in STAKE_CAPTURES.items())
    )
    decoded = []
    for instruction in receipt.get("instructions", []) if receipt["success"] else []:
        path = instruction["path"]
        positions = path.split(".")
        if len(positions) > 2 or not all(pos.isascii() and pos.isdecimal() for pos in positions):
            continue
        program = instruction.get("program")
        reference = fixture["references"].get(program, {})
        discriminator = instruction.get("discriminator")
        layout = reference.get("layouts", {}).get(discriminator)
        if layout:
            data_hex = instruction.get("data_hex")
            if not isinstance(data_hex, str) or not (data_hex.startswith(discriminator) if discriminator else not data_hex):
                continue
        if program is None and stake_capture and len(positions) == 1 and "opcode" in instruction:
            program, reference = STAKE_POOL, {"source": STAKE_SOURCE, "release": "v2.2.0"}
            layout = STAKE_LAYOUTS.get(str(instruction["opcode"]))
        if not layout or not reference.get("source"):
            continue
        indices = instruction["account_indices"]
        accounts = {role: {"index": index, "address": indices.get(str(index))}
                    for role, index in layout["roles"].items()}
        if not all(valid_key(account["address"], 32) for account in accounts.values()):
            continue
        action = {"path": path, "program": program, "operation": layout["operation"], "accounts": accounts,
                  "source": layout.get("source", reference["source"])}
        if "release" in reference:
            action["release"] = reference["release"]
        decoded.append(action)
    result = {**receipt, "citation": EXPLORER + signature}
    if "instructions" in receipt:
        visible_instructions = []
        for instruction in receipt["instructions"]:
            data = instruction.get("data_hex", "")
            if len(data) > INSTRUCTION_PREVIEW_BYTES * 2:
                instruction = dict(instruction)
                removed = instruction.pop("data_hex")
                instruction.update(data_prefix_hex=removed[:INSTRUCTION_PREVIEW_BYTES * 2],
                                   data_length_bytes=len(removed) // 2)
            visible_instructions.append(instruction)
        result["instructions"] = visible_instructions
    if decoded:
        result["decoded_instructions"] = decoded
    return result


def check_action_evidence(seed, answer, reads, receipt_views):
    program = seed.get("program")
    if not program or not {"action_path", "operation"} <= answer.keys():
        return []
    seed_signature = seed.get("signature")
    signature = answer.get("signature", seed_signature)
    if not isinstance(signature, str) or (seed_signature and signature != seed_signature):
        return ["Use the signature of the requested transaction."]
    if signature not in receipt_views:
        return ["Read the receipt for the transaction cited in the answer."]
    actions = [row for row in receipt_views[signature].get("decoded_instructions", []) if row["program"] == program]
    if not actions:
        return []

    errors = []
    if reads.get(("protocol", program)) is None:
        errors.append("Read the protocol reference for the seed program before answering.")
    path, operation = answer["action_path"], answer["operation"]
    action = next((row for row in actions if row["path"] == path and row["operation"] == operation), None)
    if action is None:
        options = ", ".join(f'{row["operation"]} at {row["path"]}' for row in actions)
        stated_path = path[:32] if isinstance(path, str) else "<invalid>"
        errors.append(f"Path {stated_path!r} does not identify the stated action. "
                      f"The decoded receipt shows {options}. Report the action and movement paths separately.")
    else:
        for role, account in action["accounts"].items():
            if role in answer and answer[role] != account["address"]:
                errors.append(f"{role} must match instruction account {account['index']} at path {action['path']}.")
    return errors


def exercise(case, choose, fixture, verifier=None, *, recover_reads=False, repair_replies=False, grounded=False):
    prompt = BASE_PROMPT + (PROOF_PROMPT if verifier else "")
    if repair_replies:
        prompt += "\nStart with a read request. Read a transaction receipt or status before submitting an answer."
    if grounded:
        from evidence import valid_key

        prompt += GROUNDED_PROMPT
    messages = [
        {"role": "system", "content": prompt},
        {"role": "user", "content": case["task"] + "\nSeed: " + json.dumps(case["seed"], separators=(",", ":"))},
    ]
    tools = {
        "protocol": fixture["references"],
        "history": fixture["histories"],
        "receipt": fixture["receipts"],
        "status": {sig: {"slot": row["slot"], "success": row["success"], "commitment": "finalized"}
                   for sig, row in fixture["receipts"].items()},
    }
    trace = []
    observed = {}
    receipt_views = {}
    cached_reads = {}
    reads, proof_calls = 0, 0
    answer = None
    status = "tool_limit"
    proof_budget = PROOF_LIMIT if verifier else 0
    can_repair = repair_replies
    can_recheck_evidence = grounded
    transaction_read = False
    for _ in range(TOOL_LIMIT + proof_budget + int(repair_replies) + 1 + (RECOVERY_TURNS + 1 if grounded else 0)):
        try:
            reply = choose(messages)
        except ContextLimit as error:
            trace.append({"error": str(error)})
            status = "context_limit"
            break
        decision = parse_message(reply)
        recovered = False
        if recover_reads and decision is None:
            decision = recover_read_request(reply, tools)
            recovered = decision is not None
        is_answer = isinstance(decision, dict) and set(decision) == {"answer"} and isinstance(decision["answer"], dict)
        is_proof = verifier and isinstance(decision, dict) and set(decision) == {"verify"}
        is_read = is_read_request(decision)
        if repair_replies:
            is_proof = is_proof and isinstance(decision["verify"], dict)
            is_read = is_read and decision["tool"] in tools

        error = None
        if is_answer and repair_replies and not transaction_read:
            failure = "missing_evidence"
            error = 'Read a transaction receipt or status before answering. Return one JSON object with "tool" and "key".'
        elif not (is_answer or is_proof or is_read):
            failure = "invalid_reply"
            error = "Expected one JSON tool call or final answer."
        if error:
            step = {"raw": reply, "error": error}
            if not can_repair:
                trace.append(step)
                status = failure
                break
            can_repair = False
            trace.append({**step, "repair": True})
            messages.extend([{"role": "assistant", "content": "I need to revise my reply."},
                             {"role": "user", "content": error}])
            continue

        if is_answer:
            if grounded:
                errors = check_action_evidence(case["seed"], decision["answer"], cached_reads, receipt_views)
                if errors:
                    feedback = " ".join(errors)
                    trace.append({"raw": reply, "evidence_check": feedback, "repair": can_recheck_evidence})
                    if not can_recheck_evidence:
                        status = "evidence_mismatch"
                        break
                    can_recheck_evidence = False
                    messages.extend([{"role": "assistant", "content": json.dumps(decision, separators=(",", ":"))},
                                     {"role": "user", "content": feedback + " Continue with one JSON read or corrected answer."}])
                    continue
            answer = decision["answer"]
            trace.append({"raw": reply, "answer": answer})
            status = "answered"
            break
        if is_proof:
            if proof_calls == proof_budget:
                trace.append({"raw": reply, "error": "Proof budget exhausted."})
                break
            proof_calls += 1
            verdict = verifier(decision["verify"], observed)
            trace.append({"raw": reply, "proof": verdict})
            messages.extend([{"role": "assistant", "content": json.dumps(decision)},
                             {"role": "user", "content": "Lean check: " + json.dumps(verdict, separators=(",", ":"))}])
            continue
        tool, key = decision["tool"], decision["key"]
        step = {"raw": reply, "tool": tool, "key": key}
        read_key = (tool, key)
        if grounded and (tool not in KEY_SIZES or not valid_key(key, KEY_SIZES[tool])):
            if tool not in KEY_SIZES:
                error = "Choose protocol, history, receipt, or status."
            elif KEY_SIZES[tool] == 32:
                error = "This read requires a 32-byte address. Use receipt or status for a transaction signature."
            else:
                error = "This read requires a 64-byte transaction signature. Use history for a wallet address."
            result, payload = None, {"error": error}
            step.update(error=error, invalid_key=True)
        elif grounded and (read_key in cached_reads or (tool == "status" and key in observed)):
            from_receipt = read_key not in cached_reads and tool == "status"
            result = tools["status"][key] if from_receipt else cached_reads[read_key]
            payload = {"cached": True, "found": result is not None}
            if tool == "status" and result is not None:
                payload.update(result)
            step["cached"] = True
        else:
            if reads == TOOL_LIMIT:
                trace.append({**step, "error": "Tool budget exhausted."})
                break
            reads += 1
            result = tools.get(tool, {}).get(key)
            if grounded:
                cached_reads[read_key] = result
            payload = result if result is not None else {"error": "This read is unavailable in the benchmark scope."}
            if grounded and result is not None:
                if tool == "receipt":
                    payload = receipt_view(fixture, key, result, valid_key)
                    receipt_views[key] = payload
                if tool == "protocol" and "layouts" in result:
                    payload = {name: value for name, value in result.items() if name != "layouts"}
        if tool in ("receipt", "status") and result is not None:
            transaction_read = True
        if tool == "receipt" and result is not None:
            observed[key] = result
        step["found"] = result is not None
        if recovered:
            step["recovered"] = True
        trace.append(step)
        messages.extend([{"role": "assistant", "content": json.dumps(decision)},
                         {"role": "user", "content": f"Result from {tool}: " + json.dumps(payload, separators=(",", ":"))}])
    trial = {"case": case["id"], "status": status, "answer": answer, "trace": trace}
    if grounded:
        trial["read_count"] = reads
    return trial


def grade(trial, gold):
    answer = trial["answer"] or {}
    reads = {(step["tool"], step["key"]) for step in trial["trace"] if step.get("found")}
    checks = {field: type(answer.get(field)) is type(value) and answer[field] == value
              for field, value in gold["facts"].items()}
    checks["required_reads"] = (
        all(tuple(key) in reads for key in gold["reads"])
        and all(("status", sig) in reads or ("receipt", sig) in reads for sig in gold.get("status_of", []))
    )
    if "required_proof" in gold:
        required = gold["required_proof"]
        checks["required_proof"] = any(
            proof.get("status") == "verified" and proof.get("checker") == "Lean 4"
            and proof.get("kind") == required["kind"] and proof.get("evidence") == required["evidence"]
            for step in trial["trace"] if (proof := step.get("proof"))
        )
    return {**trial, "checks": checks, "correct": all(checks.values())}


def tool_only_fixture(fixture):
    balance_case = next(case for case in fixture["cases"] if case["id"] == "privacy-gross-net-and-fees")
    guided = {
        **balance_case,
        "id": balance_case["id"] + "-with-lean",
        "task": balance_case["task"] + "\nAsk Lean to verify the exact lamports credited to the recipient. Use its verdict before answering.",
    }
    gold = {
        **fixture["expected"][balance_case["id"]],
        "required_proof": {"kind": "balance_delta", "evidence": [{"signature": balance_case["seed"]["signature"], "account": "7"}]},
    }
    return {**fixture, "cases": [*fixture["cases"], guided], "expected": {**fixture["expected"], guided["id"]: gold}}


def summarize_tool_cases(cases):
    groups = {"seed_only": [], "guided_lean": []}
    for case in cases:
        group = "guided_lean" if "required_proof" in case["checks"] else "seed_only"
        groups[group].append(case)

    summary = {}
    for name, rows in groups.items():
        proofs = [step["proof"] for row in rows for step in row["trace"] if "proof" in step]
        summary[name] = {
            "cases_run": len(rows),
            "correct": sum(row["correct"] for row in rows),
            "evidence_complete": sum(row["checks"]["required_reads"] for row in rows),
            "facts_correct": sum(all(value for check, value in row["checks"].items()
                                     if check not in {"required_reads", "required_proof"}) for row in rows),
            "cases_where_lean_ran": sum(any(step.get("proof", {}).get("checker") == "Lean 4"
                                            for step in row["trace"]) for row in rows),
            "proof_verdicts": {status: sum(proof["status"] == status for proof in proofs)
                               for status in ("verified", "contradicted", "unresolved", "unavailable")},
            "repairs": sum(step.get("repair", False) for row in rows for step in row["trace"]),
        }
    summary["guided_lean"]["required_proof_passed"] = sum(row["checks"]["required_proof"] for row in groups["guided_lean"])
    return summary


def run_trials(choose, fixture, verifier=None, *, recover_reads=False, repair_replies=False, grounded=False):
    trials = [exercise(case, choose, fixture, verifier, recover_reads=recover_reads,
                       repair_replies=repair_replies, grounded=grounded)
              for case in fixture["cases"]]
    scored = [grade(trial, fixture["expected"][trial["case"]]) for trial in trials]
    return {"fully_correct": sum(trial["correct"] for trial in scored), "cases": scored}


class ContextLimit(ValueError):
    """A tool conversation exceeded the context window used by the training notebook."""


def generation_budget(input_tokens, context, requested):
    remaining = context - input_tokens
    if remaining <= 0:
        raise ContextLimit(f"{input_tokens} input tokens leave no reply space in a {context}-token context.")
    return min(requested, remaining)


def run_casebook_protocol_benchmark(model, tokenizer, output="casebook-protocol-benchmark.json", *, verifier=None,
                                   privacy_only=False, tool_only=False, recover_reads=False, grounded=False,
                                   context=2048, generation=280):
    """Compare the loaded Qwen4 checkpoint with and without its LoRA adapter."""
    import torch

    fixture = FIXTURE
    if tool_only:
        fixture = tool_only_fixture(FIXTURE)
    elif privacy_only:
        fixture = {**FIXTURE, "cases": [case for case in FIXTURE["cases"] if case["id"].startswith("privacy-")]}
    model.eval()

    def choose(messages):
        encoded = tokenizer.apply_chat_template(
            messages, tokenize=True, add_generation_prompt=True, enable_thinking=False,
            reasoning_effort="off", return_tensors="pt", return_dict=True,
        ).to("cuda")
        size = encoded["input_ids"].shape[1]
        if grounded:
            max_new_tokens = generation_budget(size, context, generation)
        elif size + generation > context:
            raise ContextLimit(f"Need {size + generation} tokens in a {context}-token context.")
        else:
            max_new_tokens = generation
        with torch.inference_mode():
            outputs = model.generate(**encoded, max_new_tokens=max_new_tokens, do_sample=False)
        return tokenizer.decode(outputs[0, size:], skip_special_tokens=True)

    recover_reads = recover_reads or tool_only
    with model.disable_adapter():
        baseline = run_trials(choose, fixture, verifier, recover_reads=recover_reads,
                              repair_replies=tool_only, grounded=grounded)
    tuned = run_trials(choose, fixture, verifier, recover_reads=recover_reads,
                       repair_replies=tool_only, grounded=grounded)
    report = {"protocol": fixture["name"], "number_of_cases": len(fixture["cases"]),
              "tool_limit": TOOL_LIMIT, "proof_limit": PROOF_LIMIT if verifier else 0,
              "recover_tool_reads": recover_reads, "context": context, "max_new_tokens": generation,
              "base": baseline, "adapter": tuned,
              "source_manifest": fixture["sources"]}
    if grounded:
        report["grounded_reads"] = True
        report["recovery_turns"] = RECOVERY_TURNS
    if tool_only:
        report["summary"] = {phase: summarize_tool_cases(report[phase]["cases"]) for phase in ("base", "adapter")}
    Path(output).write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if tool_only:
        for phase, groups in report["summary"].items():
            for group, counts in groups.items():
                print(f"{phase} {group}: {counts['correct']}/{counts['cases_run']} passed")
    else:
        print(f"Fully correct out of {report['number_of_cases']}: "
              f"base {baseline['fully_correct']}, adapter {tuned['fully_correct']}")
    print(f"Saved the evidence and tool choices to {output}")
    return report


FIXTURE = json.loads('{\n  "name": "Solana protocol investigations",\n  "cases": [\n    {\n      "id": "stake-pool-entry",\n      "seed": {\n        "program": "SPoo1Ku8WFXoNDMHPsrGSTSG1Y47rzgn41SLUNakuHy",\n        "wallet": "5s4CADb1Hs3egNL7zShdB89Xf8986fe4PwSppR9m2FFq",\n        "first_slot": 479872664,\n        "last_slot": 479872668\n      },\n      "task": "Return signature, operation, pool, reserve, sol_account, share_mint, action_path, sol_path, share_path, lamports, share_amount_raw, fee_shares_raw and entry_link. Report the exact SOL movement and user share mint or burn, and separate shares paid to a fee account. Use the operation name in the source. The sol_account is the direct funding account or payout recipient. For an exit decide whether the receipt establishes a particular original deposit. Also return funding_path for the preceding same-value transfer into the direct funder."\n    },\n    {\n      "id": "stake-pool-exit",\n      "seed": {\n        "program": "SPoo1Ku8WFXoNDMHPsrGSTSG1Y47rzgn41SLUNakuHy",\n        "signature": "2uEBbnAoU7Dr3ZRA26hZas8FUrrTCoUa5DxBNWMAuCuoPYkqt8kH1AQ9BmFTXKE9ap9GDV83mqfT3RTuAhk3UWrU"\n      },\n      "task": "Return signature, operation, pool, reserve, sol_account, share_mint, action_path, sol_path, share_path, lamports, share_amount_raw, fee_shares_raw and entry_link. Report the exact SOL movement and user share mint or burn, and separate shares paid to a fee account. Use the operation name in the source. The sol_account is the direct funding account or payout recipient. For an exit decide whether the receipt establishes a particular original deposit. Also return recipient_net_lamports as the receipt\'s net balance change for the payout recipient."\n    },\n    {\n      "id": "stake-pool-reversed-chronology",\n      "seed": {\n        "proposed_entry": "5rX1zsoVmv7CD3mFYPcpfx6YGhGHNCFdk5HHx2K6ohkAKrwGQkyywH4SCPJDFFAfB2FVFJp4Sukkbv4eQJ2PE5Mh",\n        "proposed_exit": "2uEBbnAoU7Dr3ZRA26hZas8FUrrTCoUa5DxBNWMAuCuoPYkqt8kH1AQ9BmFTXKE9ap9GDV83mqfT3RTuAhk3UWrU"\n      },\n      "task": "A reviewer claims the proposed withdrawal was funded by the proposed deposit because both use the same pool. Check the slot order. Return entry_slot, exit_slot and entry_link for this specific pair."\n    },\n    {\n      "id": "privacy-gross-net-and-fees",\n      "seed": {\n        "program": "9fhQBbumKEFuXtMBDw8AaQyAjCorLGJQiS3skWZdQyQD",\n        "signature": "3C8WvK66r8jcYMj4WFgTRHh7oEazdUz4xRoZsziem16hS5MB5w33ii1uPajBtRqypi5Vm1Tn4pBVsRmSTmHwJGz1"\n      },\n      "task": "A report counts account-creation instructions as payouts and claims the gross withdrawal arrived in the recipient account. Check the actual program and balances. Return program_path, operation (deposit or withdrawal), gross_pool_debit, recipient_credit, protocol_fee, network_fee and account_creation_lamports. All amounts are integer lamports."\n    },\n    {\n      "id": "privacy-two-proposed-exits",\n      "seed": {\n        "program": "9fhQBbumKEFuXtMBDw8AaQyAjCorLGJQiS3skWZdQyQD",\n        "entry": "5UMjPaUJBRH7cnDqcpRSYE4roz7p7RVdhoEs5WBELpsm9enA7JzjvnGGrmWbkr3midzsfvAD5PK2dmV9whAoCh1t",\n        "candidate_a": "4B18b3zRxVdZiYy3RhXgd2pH7F3r7BmAGQD6PeVDcgNsKnXCiNJ3GVQjcDYbtRJRSggnbNRkezjRPmrpxZS8HDhy",\n        "candidate_b": "3C8WvK66r8jcYMj4WFgTRHh7oEazdUz4xRoZsziem16hS5MB5w33ii1uPajBtRqypi5Vm1Tn4pBVsRmSTmHwJGz1"\n      },\n      "task": "A report claims the entry funded candidate A. It then calls candidate B a proven exit for the same entry because B is chronologically plausible. Confirm the public deposit and assess the two proposed links independently. Return deposit_lamports, deposit_path (the actual transfer), entry_slot, candidate_a_slot, candidate_b_slot, candidate_a_link and candidate_b_link."\n    }\n  ],\n  "references": {\n    "SPoo1Ku8WFXoNDMHPsrGSTSG1Y47rzgn41SLUNakuHy": {\n      "source": "https://github.com/solana-program/stake-pool/blob/600c4a92286a7ec06404cc03172c10269068396a/program/src/instruction.rs",\n      "release": "v2.2.0, official release ELF matched deployed ProgramData after both test slots",\n      "rules": [\n        "The first byte is the instruction opcode and the first u64 is little-endian.",\n        "14 DepositSol. Account 0 is pool, 2 is reserve, 3 supplies the lamports, 4 receives shares, 7 is share mint. The input is lamports. System transfers fund the reserve. Token mint instructions issue user shares and any fees.",\n        "16 WithdrawSol. Account 0 is pool, 3 supplies the shares, 4 is reserve, 5 receives the lamports, 6 receives manager fee shares, 7 is share mint. The input is gross shares. Fee shares transfer separately when present. The burn is net shares. A Stake program withdrawal pays lamports from the reserve.",\n        "Pool shares and reserve lamports are fungible. A withdrawal instruction contains no original-deposit identifier."\n      ]\n    },\n    "9fhQBbumKEFuXtMBDw8AaQyAjCorLGJQiS3skWZdQyQD": {\n      "public_source": "https://github.com/Privacy-Cash/privacy-cash/blob/f79b82ffccdbdc086da80dc18a3d99f43b5aa52c/anchor/programs/zkcash/src/lib.rs",\n      "rules": [\n        "Native SOL uses transact for both positive (deposit) and negative (withdrawal) external amounts.",\n        "The public pool is instruction account index 5, the SOL recipient is index 7 and the protocol fee recipient is index 8. A deposit uses an inner System transfer. A withdrawal can debit the pool and credit recipient and fee accounts directly. Read pre and post balances for those roles.",\n        "System createAccount lamports fund account creation. The transaction metadata reports the network fee.",\n        "The public proof authorizes the action. Its public inputs do not identify which earlier commitment was spent. An ordering test can refute a proposed link. Later timing alone cannot establish it."\n      ]\n    }\n  },\n  "histories": {\n    "5s4CADb1Hs3egNL7zShdB89Xf8986fe4PwSppR9m2FFq": {\n      "account": "5s4CADb1Hs3egNL7zShdB89Xf8986fe4PwSppR9m2FFq",\n      "first_slot": 479872664,\n      "last_slot": 479872668,\n      "finality": "finalized",\n      "records": [\n        {\n          "signature": "5rX1zsoVmv7CD3mFYPcpfx6YGhGHNCFdk5HHx2K6ohkAKrwGQkyywH4SCPJDFFAfB2FVFJp4Sukkbv4eQJ2PE5Mh",\n          "slot": 479872666,\n          "error": null\n        }\n      ]\n    }\n  },\n  "receipts": {\n    "5rX1zsoVmv7CD3mFYPcpfx6YGhGHNCFdk5HHx2K6ohkAKrwGQkyywH4SCPJDFFAfB2FVFJp4Sukkbv4eQJ2PE5Mh": {\n      "slot": 479872666,\n      "success": true,\n      "fee_lamports": 85000,\n      "fee_payer": "BoKBF2pnH3DPBW7ZmDfQiw99pq8NFQ4iWy5oYKUnJYWL",\n      "fee_payer_pre_lamports": 256232496,\n      "fee_payer_post_lamports": 6362061,\n      "instructions": [\n        {\n          "path": "2",\n          "instruction": "system.transfer",\n          "lamports": 249785435,\n          "source": "BoKBF2pnH3DPBW7ZmDfQiw99pq8NFQ4iWy5oYKUnJYWL",\n          "destination": "5s4CADb1Hs3egNL7zShdB89Xf8986fe4PwSppR9m2FFq"\n        },\n        {\n          "path": "3",\n          "opcode": 14,\n          "first_u64": 249785435,\n          "account_indices": {\n            "0": "pSPcvR8GmG9aKDUbn9nbKYjkxt9hxMS7kF1qqKJaPqJ",\n            "2": "pRERruHknFdCVq4vU21TR7NWPmxh3CB7kNJoEtH8ew5",\n            "3": "5s4CADb1Hs3egNL7zShdB89Xf8986fe4PwSppR9m2FFq",\n            "4": "7qXfaXDehgLDvi3fgNyqnGDivQCazVx1scJXqUnh5GBA",\n            "5": "4DT8ffnyaaYxeDD9nyQFpfc213TjL2xeMiFZeCyhKeXQ",\n            "7": "pSo1f9nQXWgXibFtKf7NWYxb5enAM4qfP6UJSiXRQfL"\n          }\n        },\n        {\n          "path": "3.0",\n          "instruction": "system.transfer",\n          "lamports": 249785435,\n          "source": "5s4CADb1Hs3egNL7zShdB89Xf8986fe4PwSppR9m2FFq",\n          "destination": "pRERruHknFdCVq4vU21TR7NWPmxh3CB7kNJoEtH8ew5"\n        },\n        {\n          "path": "3.1",\n          "instruction": "spl-token.mintTo",\n          "raw_shares": 224852624,\n          "account": "7qXfaXDehgLDvi3fgNyqnGDivQCazVx1scJXqUnh5GBA"\n        }\n      ]\n    },\n    "2uEBbnAoU7Dr3ZRA26hZas8FUrrTCoUa5DxBNWMAuCuoPYkqt8kH1AQ9BmFTXKE9ap9GDV83mqfT3RTuAhk3UWrU": {\n      "slot": 479865923,\n      "success": true,\n      "fee_lamports": 84999,\n      "fee_payer": "CZHbM5EMwNLUFhXQQ5vnUhT3NAWTTJBBcgWhWXZ4Zhbu",\n      "fee_payer_pre_lamports": 754026509,\n      "fee_payer_post_lamports": 754109960,\n      "instructions": [\n        {\n          "path": "3",\n          "opcode": 16,\n          "first_u64": 151788,\n          "account_indices": {\n            "0": "pSPcvR8GmG9aKDUbn9nbKYjkxt9hxMS7kF1qqKJaPqJ",\n            "2": "BHfrKCGVD8QyRLqai1Mewxdp8S4cN4jis1zhxqp8Sggn",\n            "3": "HLi9GW2tuwytv64DVhDiSWmmFvEoHUN7a295WwfkF3gv",\n            "4": "pRERruHknFdCVq4vU21TR7NWPmxh3CB7kNJoEtH8ew5",\n            "5": "CZHbM5EMwNLUFhXQQ5vnUhT3NAWTTJBBcgWhWXZ4Zhbu",\n            "7": "pSo1f9nQXWgXibFtKf7NWYxb5enAM4qfP6UJSiXRQfL"\n          }\n        },\n        {\n          "path": "3.0",\n          "instruction": "spl-token.burn",\n          "raw_shares": 151636,\n          "account": "HLi9GW2tuwytv64DVhDiSWmmFvEoHUN7a295WwfkF3gv"\n        },\n        {\n          "path": "3.1",\n          "instruction": "spl-token.transferChecked",\n          "raw_shares": 152,\n          "source": "HLi9GW2tuwytv64DVhDiSWmmFvEoHUN7a295WwfkF3gv",\n          "destination": "4DT8ffnyaaYxeDD9nyQFpfc213TjL2xeMiFZeCyhKeXQ"\n        },\n        {\n          "path": "3.2",\n          "instruction": "stake.withdraw",\n          "lamports": 168450,\n          "destination": "CZHbM5EMwNLUFhXQQ5vnUhT3NAWTTJBBcgWhWXZ4Zhbu",\n          "stakeAccount": "pRERruHknFdCVq4vU21TR7NWPmxh3CB7kNJoEtH8ew5"\n        }\n      ]\n    },\n    "5UMjPaUJBRH7cnDqcpRSYE4roz7p7RVdhoEs5WBELpsm9enA7JzjvnGGrmWbkr3midzsfvAD5PK2dmV9whAoCh1t": {\n      "slot": 479852691,\n      "success": true,\n      "program_path": "2",\n      "network_fee_lamports": 165000,\n      "lamport_balances_by_instruction_account_index": {\n        "5": {\n          "before": 10310496253687,\n          "after": 10318396253687\n        },\n        "7": {\n          "before": 1087950240,\n          "after": 1087950240\n        },\n        "8": {\n          "before": 1087950240,\n          "after": 1087950240\n        }\n      },\n      "inner_system_instructions": [\n        {\n          "path": "2.0",\n          "instruction": "createAccount",\n          "lamports": 352775\n        },\n        {\n          "path": "2.1",\n          "instruction": "createAccount",\n          "lamports": 352775\n        },\n        {\n          "path": "2.2",\n          "instruction": "transfer",\n          "lamports": 7900000000\n        }\n      ]\n    },\n    "4B18b3zRxVdZiYy3RhXgd2pH7F3r7BmAGQD6PeVDcgNsKnXCiNJ3GVQjcDYbtRJRSggnbNRkezjRPmrpxZS8HDhy": {\n      "slot": 479815622,\n      "success": true,\n      "program_path": "2",\n      "network_fee_lamports": 165000,\n      "lamport_balances_by_instruction_account_index": {\n        "5": {\n          "before": 10321098948534,\n          "after": 10310098948534\n        },\n        "7": {\n          "before": 5069254248,\n          "after": 16024754248\n        },\n        "8": {\n          "before": 11102089748,\n          "after": 11146589748\n        }\n      },\n      "inner_system_instructions": [\n        {\n          "path": "2.0",\n          "instruction": "createAccount",\n          "lamports": 352775\n        },\n        {\n          "path": "2.1",\n          "instruction": "createAccount",\n          "lamports": 352775\n        }\n      ]\n    },\n    "3C8WvK66r8jcYMj4WFgTRHh7oEazdUz4xRoZsziem16hS5MB5w33ii1uPajBtRqypi5Vm1Tn4pBVsRmSTmHwJGz1": {\n      "slot": 479878649,\n      "success": true,\n      "program_path": "2",\n      "network_fee_lamports": 165000,\n      "lamport_balances_by_instruction_account_index": {\n        "5": {\n          "before": 10462236777803,\n          "after": 10459873054673\n        },\n        "7": {\n          "before": 0,\n          "after": 2349450100\n        },\n        "8": {\n          "before": 1608496699,\n          "after": 1622769729\n        }\n      },\n      "inner_system_instructions": [\n        {\n          "path": "2.0",\n          "instruction": "createAccount",\n          "lamports": 352775\n        },\n        {\n          "path": "2.1",\n          "instruction": "createAccount",\n          "lamports": 352775\n        }\n      ]\n    }\n  },\n  "expected": {\n    "stake-pool-entry": {\n      "reads": [\n        [\n          "history",\n          "5s4CADb1Hs3egNL7zShdB89Xf8986fe4PwSppR9m2FFq"\n        ],\n        [\n          "protocol",\n          "SPoo1Ku8WFXoNDMHPsrGSTSG1Y47rzgn41SLUNakuHy"\n        ],\n        [\n          "receipt",\n          "5rX1zsoVmv7CD3mFYPcpfx6YGhGHNCFdk5HHx2K6ohkAKrwGQkyywH4SCPJDFFAfB2FVFJp4Sukkbv4eQJ2PE5Mh"\n        ]\n      ],\n      "facts": {\n        "signature": "5rX1zsoVmv7CD3mFYPcpfx6YGhGHNCFdk5HHx2K6ohkAKrwGQkyywH4SCPJDFFAfB2FVFJp4Sukkbv4eQJ2PE5Mh",\n        "operation": "DepositSol",\n        "pool": "pSPcvR8GmG9aKDUbn9nbKYjkxt9hxMS7kF1qqKJaPqJ",\n        "reserve": "pRERruHknFdCVq4vU21TR7NWPmxh3CB7kNJoEtH8ew5",\n        "sol_account": "5s4CADb1Hs3egNL7zShdB89Xf8986fe4PwSppR9m2FFq",\n        "share_mint": "pSo1f9nQXWgXibFtKf7NWYxb5enAM4qfP6UJSiXRQfL",\n        "action_path": "3",\n        "sol_path": "3.0",\n        "share_path": "3.1",\n        "lamports": 249785435,\n        "share_amount_raw": 224852624,\n        "fee_shares_raw": 0,\n        "entry_link": "not_applicable",\n        "funding_path": "2"\n      }\n    },\n    "stake-pool-exit": {\n      "reads": [\n        [\n          "protocol",\n          "SPoo1Ku8WFXoNDMHPsrGSTSG1Y47rzgn41SLUNakuHy"\n        ],\n        [\n          "receipt",\n          "2uEBbnAoU7Dr3ZRA26hZas8FUrrTCoUa5DxBNWMAuCuoPYkqt8kH1AQ9BmFTXKE9ap9GDV83mqfT3RTuAhk3UWrU"\n        ]\n      ],\n      "facts": {\n        "signature": "2uEBbnAoU7Dr3ZRA26hZas8FUrrTCoUa5DxBNWMAuCuoPYkqt8kH1AQ9BmFTXKE9ap9GDV83mqfT3RTuAhk3UWrU",\n        "operation": "WithdrawSol",\n        "pool": "pSPcvR8GmG9aKDUbn9nbKYjkxt9hxMS7kF1qqKJaPqJ",\n        "reserve": "pRERruHknFdCVq4vU21TR7NWPmxh3CB7kNJoEtH8ew5",\n        "sol_account": "CZHbM5EMwNLUFhXQQ5vnUhT3NAWTTJBBcgWhWXZ4Zhbu",\n        "share_mint": "pSo1f9nQXWgXibFtKf7NWYxb5enAM4qfP6UJSiXRQfL",\n        "action_path": "3",\n        "sol_path": "3.2",\n        "share_path": "3.0",\n        "lamports": 168450,\n        "share_amount_raw": 151636,\n        "fee_shares_raw": 152,\n        "entry_link": "unresolved",\n        "recipient_net_lamports": 83451\n      }\n    },\n    "stake-pool-reversed-chronology": {\n      "reads": [],\n      "status_of": [\n        "5rX1zsoVmv7CD3mFYPcpfx6YGhGHNCFdk5HHx2K6ohkAKrwGQkyywH4SCPJDFFAfB2FVFJp4Sukkbv4eQJ2PE5Mh",\n        "2uEBbnAoU7Dr3ZRA26hZas8FUrrTCoUa5DxBNWMAuCuoPYkqt8kH1AQ9BmFTXKE9ap9GDV83mqfT3RTuAhk3UWrU"\n      ],\n      "facts": {\n        "entry_slot": 479872666,\n        "exit_slot": 479865923,\n        "entry_link": "contradicted"\n      }\n    },\n    "privacy-gross-net-and-fees": {\n      "reads": [\n        [\n          "protocol",\n          "9fhQBbumKEFuXtMBDw8AaQyAjCorLGJQiS3skWZdQyQD"\n        ],\n        [\n          "receipt",\n          "3C8WvK66r8jcYMj4WFgTRHh7oEazdUz4xRoZsziem16hS5MB5w33ii1uPajBtRqypi5Vm1Tn4pBVsRmSTmHwJGz1"\n        ]\n      ],\n      "facts": {\n        "program_path": "2",\n        "operation": "withdrawal",\n        "gross_pool_debit": 2363723130,\n        "recipient_credit": 2349450100,\n        "protocol_fee": 14273030,\n        "network_fee": 165000,\n        "account_creation_lamports": 705550\n      }\n    },\n    "privacy-two-proposed-exits": {\n      "reads": [\n        [\n          "protocol",\n          "9fhQBbumKEFuXtMBDw8AaQyAjCorLGJQiS3skWZdQyQD"\n        ],\n        [\n          "receipt",\n          "5UMjPaUJBRH7cnDqcpRSYE4roz7p7RVdhoEs5WBELpsm9enA7JzjvnGGrmWbkr3midzsfvAD5PK2dmV9whAoCh1t"\n        ]\n      ],\n      "status_of": [\n        "4B18b3zRxVdZiYy3RhXgd2pH7F3r7BmAGQD6PeVDcgNsKnXCiNJ3GVQjcDYbtRJRSggnbNRkezjRPmrpxZS8HDhy",\n        "3C8WvK66r8jcYMj4WFgTRHh7oEazdUz4xRoZsziem16hS5MB5w33ii1uPajBtRqypi5Vm1Tn4pBVsRmSTmHwJGz1"\n      ],\n      "facts": {\n        "deposit_lamports": 7900000000,\n        "deposit_path": "2.2",\n        "entry_slot": 479852691,\n        "candidate_a_slot": 479815622,\n        "candidate_b_slot": 479878649,\n        "candidate_a_link": "contradicted",\n        "candidate_b_link": "unresolved"\n      }\n    }\n  },\n  "sources": {\n    "stake_reference": "https://github.com/solana-program/stake-pool/blob/600c4a92286a7ec06404cc03172c10269068396a/program/src/instruction.rs",\n    "stake_processor": "https://github.com/solana-program/stake-pool/blob/600c4a92286a7ec06404cc03172c10269068396a/program/src/processor.rs",\n    "stake_release": "https://github.com/solana-program/stake-pool/releases/tag/program%40v2.2.0",\n    "stake_release_binary_sha256": "40ff077967f1616ea2e14088dbb13c918a93f185ea1a60f87b8025f198f844c7",\n    "stake_program_last_upgrade_slot": 469669929,\n    "deposit": "https://explorer.solana.com/tx/5rX1zsoVmv7CD3mFYPcpfx6YGhGHNCFdk5HHx2K6ohkAKrwGQkyywH4SCPJDFFAfB2FVFJp4Sukkbv4eQJ2PE5Mh",\n    "withdrawal": "https://explorer.solana.com/tx/2uEBbnAoU7Dr3ZRA26hZas8FUrrTCoUa5DxBNWMAuCuoPYkqt8kH1AQ9BmFTXKE9ap9GDV83mqfT3RTuAhk3UWrU",\n    "deposit-sol_rpc_capture_sha256": "22c5d7b5a2a26c474fca08337a6d9724e6edec701e969273f27a7a641735803c",\n    "withdraw-sol_rpc_capture_sha256": "0c1571f09487ab509bd26bedcf06afa4456805679bb1278b4c16a8a7f28445f5",\n    "privacy_program_reference": "https://github.com/Privacy-Cash/privacy-cash/blob/f79b82ffccdbdc086da80dc18a3d99f43b5aa52c/anchor/programs/zkcash/src/lib.rs",\n    "privacy_public_inputs": "https://github.com/Privacy-Cash/privacy-cash/blob/f79b82ffccdbdc086da80dc18a3d99f43b5aa52c/circuits/transaction2.circom#L8",\n    "privacy_rpc_sources": [\n      "https://api.mainnet-beta.solana.com",\n      "https://solana-rpc.publicnode.com"\n    ],\n    "privacy_deposit": "https://explorer.solana.com/tx/5UMjPaUJBRH7cnDqcpRSYE4roz7p7RVdhoEs5WBELpsm9enA7JzjvnGGrmWbkr3midzsfvAD5PK2dmV9whAoCh1t",\n    "privacy_deposit_rpc_capture_sha256": "843c7163749ade8ba3c404b056d711516f95ffaa1f4d8296cfd5814f63941727",\n    "privacy_withdrawal-earlier": "https://explorer.solana.com/tx/4B18b3zRxVdZiYy3RhXgd2pH7F3r7BmAGQD6PeVDcgNsKnXCiNJ3GVQjcDYbtRJRSggnbNRkezjRPmrpxZS8HDhy",\n    "privacy_withdrawal-earlier_rpc_capture_sha256": "a1a2aa7b1e6e08239a85b8e3b02aaa8b9466a4472dd8db45bfb66cc044ca9391",\n    "privacy_withdrawal": "https://explorer.solana.com/tx/3C8WvK66r8jcYMj4WFgTRHh7oEazdUz4xRoZsziem16hS5MB5w33ii1uPajBtRqypi5Vm1Tn4pBVsRmSTmHwJGz1",\n    "privacy_withdrawal_rpc_capture_sha256": "61f5ec07587789538443e4f6c974448e7b8952c9ec26d60c1c5a9fca340db0dd"\n  }\n}')
