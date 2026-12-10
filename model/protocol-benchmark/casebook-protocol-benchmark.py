"""Run a read-only protocol investigation exercise on frozen public evidence."""

import json
from pathlib import Path


TOOL_LIMIT = 5
PROOF_LIMIT = 2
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


def exercise(case, choose, fixture, verifier=None):
    messages = [
        {"role": "system", "content": BASE_PROMPT + (PROOF_PROMPT if verifier else "")},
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
    reads, proof_calls = 0, 0
    answer = None
    status = "tool_limit"
    proof_budget = PROOF_LIMIT if verifier else 0
    for _ in range(TOOL_LIMIT + proof_budget + 1):
        try:
            reply = choose(messages)
        except ContextLimit as error:
            trace.append({"error": str(error)})
            status = "context_limit"
            break
        decision = parse_message(reply)
        if isinstance(decision, dict) and set(decision) == {"answer"} and isinstance(decision["answer"], dict):
            answer = decision["answer"]
            trace.append({"raw": reply, "answer": answer})
            status = "answered"
            break
        if verifier and isinstance(decision, dict) and set(decision) == {"verify"}:
            if proof_calls == proof_budget:
                trace.append({"raw": reply, "error": "Proof budget exhausted."})
                break
            proof_calls += 1
            verdict = verifier(decision["verify"], observed)
            trace.append({"raw": reply, "proof": verdict})
            messages.extend([{"role": "assistant", "content": json.dumps(decision)},
                             {"role": "user", "content": "Lean check: " + json.dumps(verdict, separators=(",", ":"))}])
            continue
        if (not isinstance(decision, dict) or set(decision) != {"tool", "key"}
                or not all(isinstance(decision[k], str) for k in ("tool", "key"))):
            trace.append({"raw": reply, "error": "Expected one JSON tool call or final answer."})
            status = "invalid_reply"
            break
        tool, key = decision["tool"], decision["key"]
        if reads == TOOL_LIMIT:
            trace.append({"raw": reply, "tool": tool, "key": key, "error": "Tool budget exhausted."})
            break
        reads += 1
        result = tools.get(tool, {}).get(key)
        if tool == "receipt" and result is not None:
            observed[key] = result
        trace.append({"raw": reply, "tool": tool, "key": key, "found": result is not None})
        payload = result if result is not None else {"error": "This read is unavailable in the benchmark scope."}
        messages.extend([{"role": "assistant", "content": json.dumps(decision)},
                         {"role": "user", "content": f"Result from {tool}: " + json.dumps(payload, separators=(",", ":"))}])
    return {"case": case["id"], "status": status, "answer": answer, "trace": trace}


def grade(trial, gold):
    answer = trial["answer"] or {}
    reads = {(step["tool"], step["key"]) for step in trial["trace"] if step.get("found")}
    checks = {field: type(answer.get(field)) is type(value) and answer[field] == value
              for field, value in gold["facts"].items()}
    checks["required_reads"] = (
        all(tuple(key) in reads for key in gold["reads"])
        and all(("status", sig) in reads or ("receipt", sig) in reads for sig in gold.get("status_of", []))
    )
    return {**trial, "checks": checks, "correct": all(checks.values())}


def run_trials(choose, fixture, verifier=None):
    trials = [exercise(case, choose, fixture, verifier) for case in fixture["cases"]]
    scored = [grade(trial, fixture["expected"][trial["case"]]) for trial in trials]
    return {"fully_correct": sum(trial["correct"] for trial in scored), "cases": scored}


class ContextLimit(ValueError):
    """A tool conversation exceeded the context window used by the training notebook."""


def run_casebook_protocol_benchmark(model, tokenizer, output="casebook-protocol-benchmark.json", *, verifier=None):
    """Compare the loaded Qwen4 checkpoint with and without its LoRA adapter."""
    import torch

    context = 2048
    generation = 280
    model.eval()

    def choose(messages):
        encoded = tokenizer.apply_chat_template(
            messages, tokenize=True, add_generation_prompt=True, enable_thinking=False,
            reasoning_effort="off", return_tensors="pt", return_dict=True,
        ).to("cuda")
        size = encoded["input_ids"].shape[1]
        if size + generation > context:
            raise ContextLimit(f"Need {size + generation} tokens in a {context}-token context.")
        with torch.inference_mode():
            outputs = model.generate(**encoded, max_new_tokens=generation, do_sample=False)
        return tokenizer.decode(outputs[0, size:], skip_special_tokens=True)

    with model.disable_adapter():
        baseline = run_trials(choose, FIXTURE, verifier)
    tuned = run_trials(choose, FIXTURE, verifier)
    report = {"protocol": FIXTURE["name"], "number_of_cases": len(FIXTURE["cases"]),
              "tool_limit": TOOL_LIMIT, "proof_limit": PROOF_LIMIT if verifier else 0,
              "base": baseline, "adapter": tuned,
              "source_manifest": FIXTURE["sources"]}
    Path(output).write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Fully correct out of {report['number_of_cases']}: "
          f"base {baseline['fully_correct']}, adapter {tuned['fully_correct']}")
    print(f"Saved the evidence and tool choices to {output}")
    return report


FIXTURE = json.loads('{\n  "name": "Solana protocol investigations",\n  "cases": [\n    {\n      "id": "stake-pool-entry",\n      "seed": {\n        "program": "SPoo1Ku8WFXoNDMHPsrGSTSG1Y47rzgn41SLUNakuHy",\n        "wallet": "5s4CADb1Hs3egNL7zShdB89Xf8986fe4PwSppR9m2FFq",\n        "first_slot": 479872664,\n        "last_slot": 479872668\n      },\n      "task": "Return signature, operation, pool, reserve, sol_account, share_mint, action_path, sol_path, share_path, lamports, share_amount_raw, fee_shares_raw and entry_link. Report the exact SOL movement and user share mint or burn, and separate shares paid to a fee account. Use the operation name in the source. The sol_account is the direct funding account or payout recipient. For an exit decide whether the receipt establishes a particular original deposit. Also return funding_path for the preceding same-value transfer into the direct funder."\n    },\n    {\n      "id": "stake-pool-exit",\n      "seed": {\n        "program": "SPoo1Ku8WFXoNDMHPsrGSTSG1Y47rzgn41SLUNakuHy",\n        "signature": "2uEBbnAoU7Dr3ZRA26hZas8FUrrTCoUa5DxBNWMAuCuoPYkqt8kH1AQ9BmFTXKE9ap9GDV83mqfT3RTuAhk3UWrU"\n      },\n      "task": "Return signature, operation, pool, reserve, sol_account, share_mint, action_path, sol_path, share_path, lamports, share_amount_raw, fee_shares_raw and entry_link. Report the exact SOL movement and user share mint or burn, and separate shares paid to a fee account. Use the operation name in the source. The sol_account is the direct funding account or payout recipient. For an exit decide whether the receipt establishes a particular original deposit. Also return recipient_net_lamports as the receipt\'s net balance change for the payout recipient."\n    },\n    {\n      "id": "stake-pool-reversed-chronology",\n      "seed": {\n        "proposed_entry": "5rX1zsoVmv7CD3mFYPcpfx6YGhGHNCFdk5HHx2K6ohkAKrwGQkyywH4SCPJDFFAfB2FVFJp4Sukkbv4eQJ2PE5Mh",\n        "proposed_exit": "2uEBbnAoU7Dr3ZRA26hZas8FUrrTCoUa5DxBNWMAuCuoPYkqt8kH1AQ9BmFTXKE9ap9GDV83mqfT3RTuAhk3UWrU"\n      },\n      "task": "A reviewer claims the proposed withdrawal was funded by the proposed deposit because both use the same pool. Check the slot order. Return entry_slot, exit_slot and entry_link for this specific pair."\n    },\n    {\n      "id": "privacy-gross-net-and-fees",\n      "seed": {\n        "program": "9fhQBbumKEFuXtMBDw8AaQyAjCorLGJQiS3skWZdQyQD",\n        "signature": "3C8WvK66r8jcYMj4WFgTRHh7oEazdUz4xRoZsziem16hS5MB5w33ii1uPajBtRqypi5Vm1Tn4pBVsRmSTmHwJGz1"\n      },\n      "task": "A report counts account-creation instructions as payouts and claims the gross withdrawal arrived in the recipient account. Check the actual program and balances. Return program_path, operation (deposit or withdrawal), gross_pool_debit, recipient_credit, protocol_fee, network_fee and account_creation_lamports. All amounts are integer lamports."\n    },\n    {\n      "id": "privacy-two-proposed-exits",\n      "seed": {\n        "program": "9fhQBbumKEFuXtMBDw8AaQyAjCorLGJQiS3skWZdQyQD",\n        "entry": "5UMjPaUJBRH7cnDqcpRSYE4roz7p7RVdhoEs5WBELpsm9enA7JzjvnGGrmWbkr3midzsfvAD5PK2dmV9whAoCh1t",\n        "candidate_a": "4B18b3zRxVdZiYy3RhXgd2pH7F3r7BmAGQD6PeVDcgNsKnXCiNJ3GVQjcDYbtRJRSggnbNRkezjRPmrpxZS8HDhy",\n        "candidate_b": "3C8WvK66r8jcYMj4WFgTRHh7oEazdUz4xRoZsziem16hS5MB5w33ii1uPajBtRqypi5Vm1Tn4pBVsRmSTmHwJGz1"\n      },\n      "task": "A report claims the entry funded candidate A. It then calls candidate B a proven exit for the same entry because B is chronologically plausible. Confirm the public deposit and assess the two proposed links independently. Return deposit_lamports, deposit_path (the actual transfer), entry_slot, candidate_a_slot, candidate_b_slot, candidate_a_link and candidate_b_link."\n    }\n  ],\n  "references": {\n    "SPoo1Ku8WFXoNDMHPsrGSTSG1Y47rzgn41SLUNakuHy": {\n      "source": "https://github.com/solana-program/stake-pool/blob/600c4a92286a7ec06404cc03172c10269068396a/program/src/instruction.rs",\n      "release": "v2.2.0, official release ELF matched deployed ProgramData after both test slots",\n      "rules": [\n        "The first byte is the instruction opcode and the first u64 is little-endian.",\n        "14 DepositSol. Account 0 is pool, 2 is reserve, 3 supplies the lamports, 4 receives shares, 7 is share mint. The input is lamports. System transfers fund the reserve. Token mint instructions issue user shares and any fees.",\n        "16 WithdrawSol. Account 0 is pool, 3 supplies the shares, 4 is reserve, 5 receives the lamports, 6 receives manager fee shares, 7 is share mint. The input is gross shares. Fee shares transfer separately when present. The burn is net shares. A Stake program withdrawal pays lamports from the reserve.",\n        "Pool shares and reserve lamports are fungible. A withdrawal instruction contains no original-deposit identifier."\n      ]\n    },\n    "9fhQBbumKEFuXtMBDw8AaQyAjCorLGJQiS3skWZdQyQD": {\n      "public_source": "https://github.com/Privacy-Cash/privacy-cash/blob/f79b82ffccdbdc086da80dc18a3d99f43b5aa52c/anchor/programs/zkcash/src/lib.rs",\n      "rules": [\n        "Native SOL uses transact for both positive (deposit) and negative (withdrawal) external amounts.",\n        "The public pool is instruction account index 5, the SOL recipient is index 7 and the protocol fee recipient is index 8. A deposit uses an inner System transfer. A withdrawal can debit the pool and credit recipient and fee accounts directly. Read pre and post balances for those roles.",\n        "System createAccount lamports fund account creation. The transaction metadata reports the network fee.",\n        "The public proof authorizes the action. Its public inputs do not identify which earlier commitment was spent. An ordering test can refute a proposed link. Later timing alone cannot establish it."\n      ]\n    }\n  },\n  "histories": {\n    "5s4CADb1Hs3egNL7zShdB89Xf8986fe4PwSppR9m2FFq": {\n      "account": "5s4CADb1Hs3egNL7zShdB89Xf8986fe4PwSppR9m2FFq",\n      "first_slot": 479872664,\n      "last_slot": 479872668,\n      "finality": "finalized",\n      "records": [\n        {\n          "signature": "5rX1zsoVmv7CD3mFYPcpfx6YGhGHNCFdk5HHx2K6ohkAKrwGQkyywH4SCPJDFFAfB2FVFJp4Sukkbv4eQJ2PE5Mh",\n          "slot": 479872666,\n          "error": null\n        }\n      ]\n    }\n  },\n  "receipts": {\n    "5rX1zsoVmv7CD3mFYPcpfx6YGhGHNCFdk5HHx2K6ohkAKrwGQkyywH4SCPJDFFAfB2FVFJp4Sukkbv4eQJ2PE5Mh": {\n      "slot": 479872666,\n      "success": true,\n      "fee_lamports": 85000,\n      "fee_payer": "BoKBF2pnH3DPBW7ZmDfQiw99pq8NFQ4iWy5oYKUnJYWL",\n      "fee_payer_pre_lamports": 256232496,\n      "fee_payer_post_lamports": 6362061,\n      "instructions": [\n        {\n          "path": "2",\n          "instruction": "system.transfer",\n          "lamports": 249785435,\n          "source": "BoKBF2pnH3DPBW7ZmDfQiw99pq8NFQ4iWy5oYKUnJYWL",\n          "destination": "5s4CADb1Hs3egNL7zShdB89Xf8986fe4PwSppR9m2FFq"\n        },\n        {\n          "path": "3",\n          "opcode": 14,\n          "first_u64": 249785435,\n          "account_indices": {\n            "0": "pSPcvR8GmG9aKDUbn9nbKYjkxt9hxMS7kF1qqKJaPqJ",\n            "2": "pRERruHknFdCVq4vU21TR7NWPmxh3CB7kNJoEtH8ew5",\n            "3": "5s4CADb1Hs3egNL7zShdB89Xf8986fe4PwSppR9m2FFq",\n            "4": "7qXfaXDehgLDvi3fgNyqnGDivQCazVx1scJXqUnh5GBA",\n            "5": "4DT8ffnyaaYxeDD9nyQFpfc213TjL2xeMiFZeCyhKeXQ",\n            "7": "pSo1f9nQXWgXibFtKf7NWYxb5enAM4qfP6UJSiXRQfL"\n          }\n        },\n        {\n          "path": "3.0",\n          "instruction": "system.transfer",\n          "lamports": 249785435,\n          "source": "5s4CADb1Hs3egNL7zShdB89Xf8986fe4PwSppR9m2FFq",\n          "destination": "pRERruHknFdCVq4vU21TR7NWPmxh3CB7kNJoEtH8ew5"\n        },\n        {\n          "path": "3.1",\n          "instruction": "spl-token.mintTo",\n          "raw_shares": 224852624,\n          "account": "7qXfaXDehgLDvi3fgNyqnGDivQCazVx1scJXqUnh5GBA"\n        }\n      ]\n    },\n    "2uEBbnAoU7Dr3ZRA26hZas8FUrrTCoUa5DxBNWMAuCuoPYkqt8kH1AQ9BmFTXKE9ap9GDV83mqfT3RTuAhk3UWrU": {\n      "slot": 479865923,\n      "success": true,\n      "fee_lamports": 84999,\n      "fee_payer": "CZHbM5EMwNLUFhXQQ5vnUhT3NAWTTJBBcgWhWXZ4Zhbu",\n      "fee_payer_pre_lamports": 754026509,\n      "fee_payer_post_lamports": 754109960,\n      "instructions": [\n        {\n          "path": "3",\n          "opcode": 16,\n          "first_u64": 151788,\n          "account_indices": {\n            "0": "pSPcvR8GmG9aKDUbn9nbKYjkxt9hxMS7kF1qqKJaPqJ",\n            "2": "BHfrKCGVD8QyRLqai1Mewxdp8S4cN4jis1zhxqp8Sggn",\n            "3": "HLi9GW2tuwytv64DVhDiSWmmFvEoHUN7a295WwfkF3gv",\n            "4": "pRERruHknFdCVq4vU21TR7NWPmxh3CB7kNJoEtH8ew5",\n            "5": "CZHbM5EMwNLUFhXQQ5vnUhT3NAWTTJBBcgWhWXZ4Zhbu",\n            "7": "pSo1f9nQXWgXibFtKf7NWYxb5enAM4qfP6UJSiXRQfL"\n          }\n        },\n        {\n          "path": "3.0",\n          "instruction": "spl-token.burn",\n          "raw_shares": 151636,\n          "account": "HLi9GW2tuwytv64DVhDiSWmmFvEoHUN7a295WwfkF3gv"\n        },\n        {\n          "path": "3.1",\n          "instruction": "spl-token.transferChecked",\n          "raw_shares": 152,\n          "source": "HLi9GW2tuwytv64DVhDiSWmmFvEoHUN7a295WwfkF3gv",\n          "destination": "4DT8ffnyaaYxeDD9nyQFpfc213TjL2xeMiFZeCyhKeXQ"\n        },\n        {\n          "path": "3.2",\n          "instruction": "stake.withdraw",\n          "lamports": 168450,\n          "destination": "CZHbM5EMwNLUFhXQQ5vnUhT3NAWTTJBBcgWhWXZ4Zhbu",\n          "stakeAccount": "pRERruHknFdCVq4vU21TR7NWPmxh3CB7kNJoEtH8ew5"\n        }\n      ]\n    },\n    "5UMjPaUJBRH7cnDqcpRSYE4roz7p7RVdhoEs5WBELpsm9enA7JzjvnGGrmWbkr3midzsfvAD5PK2dmV9whAoCh1t": {\n      "slot": 479852691,\n      "success": true,\n      "program_path": "2",\n      "network_fee_lamports": 165000,\n      "lamport_balances_by_instruction_account_index": {\n        "5": {\n          "before": 10310496253687,\n          "after": 10318396253687\n        },\n        "7": {\n          "before": 1087950240,\n          "after": 1087950240\n        },\n        "8": {\n          "before": 1087950240,\n          "after": 1087950240\n        }\n      },\n      "inner_system_instructions": [\n        {\n          "path": "2.0",\n          "instruction": "createAccount",\n          "lamports": 352775\n        },\n        {\n          "path": "2.1",\n          "instruction": "createAccount",\n          "lamports": 352775\n        },\n        {\n          "path": "2.2",\n          "instruction": "transfer",\n          "lamports": 7900000000\n        }\n      ]\n    },\n    "4B18b3zRxVdZiYy3RhXgd2pH7F3r7BmAGQD6PeVDcgNsKnXCiNJ3GVQjcDYbtRJRSggnbNRkezjRPmrpxZS8HDhy": {\n      "slot": 479815622,\n      "success": true,\n      "program_path": "2",\n      "network_fee_lamports": 165000,\n      "lamport_balances_by_instruction_account_index": {\n        "5": {\n          "before": 10321098948534,\n          "after": 10310098948534\n        },\n        "7": {\n          "before": 5069254248,\n          "after": 16024754248\n        },\n        "8": {\n          "before": 11102089748,\n          "after": 11146589748\n        }\n      },\n      "inner_system_instructions": [\n        {\n          "path": "2.0",\n          "instruction": "createAccount",\n          "lamports": 352775\n        },\n        {\n          "path": "2.1",\n          "instruction": "createAccount",\n          "lamports": 352775\n        }\n      ]\n    },\n    "3C8WvK66r8jcYMj4WFgTRHh7oEazdUz4xRoZsziem16hS5MB5w33ii1uPajBtRqypi5Vm1Tn4pBVsRmSTmHwJGz1": {\n      "slot": 479878649,\n      "success": true,\n      "program_path": "2",\n      "network_fee_lamports": 165000,\n      "lamport_balances_by_instruction_account_index": {\n        "5": {\n          "before": 10462236777803,\n          "after": 10459873054673\n        },\n        "7": {\n          "before": 0,\n          "after": 2349450100\n        },\n        "8": {\n          "before": 1608496699,\n          "after": 1622769729\n        }\n      },\n      "inner_system_instructions": [\n        {\n          "path": "2.0",\n          "instruction": "createAccount",\n          "lamports": 352775\n        },\n        {\n          "path": "2.1",\n          "instruction": "createAccount",\n          "lamports": 352775\n        }\n      ]\n    }\n  },\n  "expected": {\n    "stake-pool-entry": {\n      "reads": [\n        [\n          "history",\n          "5s4CADb1Hs3egNL7zShdB89Xf8986fe4PwSppR9m2FFq"\n        ],\n        [\n          "protocol",\n          "SPoo1Ku8WFXoNDMHPsrGSTSG1Y47rzgn41SLUNakuHy"\n        ],\n        [\n          "receipt",\n          "5rX1zsoVmv7CD3mFYPcpfx6YGhGHNCFdk5HHx2K6ohkAKrwGQkyywH4SCPJDFFAfB2FVFJp4Sukkbv4eQJ2PE5Mh"\n        ]\n      ],\n      "facts": {\n        "signature": "5rX1zsoVmv7CD3mFYPcpfx6YGhGHNCFdk5HHx2K6ohkAKrwGQkyywH4SCPJDFFAfB2FVFJp4Sukkbv4eQJ2PE5Mh",\n        "operation": "DepositSol",\n        "pool": "pSPcvR8GmG9aKDUbn9nbKYjkxt9hxMS7kF1qqKJaPqJ",\n        "reserve": "pRERruHknFdCVq4vU21TR7NWPmxh3CB7kNJoEtH8ew5",\n        "sol_account": "5s4CADb1Hs3egNL7zShdB89Xf8986fe4PwSppR9m2FFq",\n        "share_mint": "pSo1f9nQXWgXibFtKf7NWYxb5enAM4qfP6UJSiXRQfL",\n        "action_path": "3",\n        "sol_path": "3.0",\n        "share_path": "3.1",\n        "lamports": 249785435,\n        "share_amount_raw": 224852624,\n        "fee_shares_raw": 0,\n        "entry_link": "not_applicable",\n        "funding_path": "2"\n      }\n    },\n    "stake-pool-exit": {\n      "reads": [\n        [\n          "protocol",\n          "SPoo1Ku8WFXoNDMHPsrGSTSG1Y47rzgn41SLUNakuHy"\n        ],\n        [\n          "receipt",\n          "2uEBbnAoU7Dr3ZRA26hZas8FUrrTCoUa5DxBNWMAuCuoPYkqt8kH1AQ9BmFTXKE9ap9GDV83mqfT3RTuAhk3UWrU"\n        ]\n      ],\n      "facts": {\n        "signature": "2uEBbnAoU7Dr3ZRA26hZas8FUrrTCoUa5DxBNWMAuCuoPYkqt8kH1AQ9BmFTXKE9ap9GDV83mqfT3RTuAhk3UWrU",\n        "operation": "WithdrawSol",\n        "pool": "pSPcvR8GmG9aKDUbn9nbKYjkxt9hxMS7kF1qqKJaPqJ",\n        "reserve": "pRERruHknFdCVq4vU21TR7NWPmxh3CB7kNJoEtH8ew5",\n        "sol_account": "CZHbM5EMwNLUFhXQQ5vnUhT3NAWTTJBBcgWhWXZ4Zhbu",\n        "share_mint": "pSo1f9nQXWgXibFtKf7NWYxb5enAM4qfP6UJSiXRQfL",\n        "action_path": "3",\n        "sol_path": "3.2",\n        "share_path": "3.0",\n        "lamports": 168450,\n        "share_amount_raw": 151636,\n        "fee_shares_raw": 152,\n        "entry_link": "unresolved",\n        "recipient_net_lamports": 83451\n      }\n    },\n    "stake-pool-reversed-chronology": {\n      "reads": [],\n      "status_of": [\n        "5rX1zsoVmv7CD3mFYPcpfx6YGhGHNCFdk5HHx2K6ohkAKrwGQkyywH4SCPJDFFAfB2FVFJp4Sukkbv4eQJ2PE5Mh",\n        "2uEBbnAoU7Dr3ZRA26hZas8FUrrTCoUa5DxBNWMAuCuoPYkqt8kH1AQ9BmFTXKE9ap9GDV83mqfT3RTuAhk3UWrU"\n      ],\n      "facts": {\n        "entry_slot": 479872666,\n        "exit_slot": 479865923,\n        "entry_link": "contradicted"\n      }\n    },\n    "privacy-gross-net-and-fees": {\n      "reads": [\n        [\n          "protocol",\n          "9fhQBbumKEFuXtMBDw8AaQyAjCorLGJQiS3skWZdQyQD"\n        ],\n        [\n          "receipt",\n          "3C8WvK66r8jcYMj4WFgTRHh7oEazdUz4xRoZsziem16hS5MB5w33ii1uPajBtRqypi5Vm1Tn4pBVsRmSTmHwJGz1"\n        ]\n      ],\n      "facts": {\n        "program_path": "2",\n        "operation": "withdrawal",\n        "gross_pool_debit": 2363723130,\n        "recipient_credit": 2349450100,\n        "protocol_fee": 14273030,\n        "network_fee": 165000,\n        "account_creation_lamports": 705550\n      }\n    },\n    "privacy-two-proposed-exits": {\n      "reads": [\n        [\n          "protocol",\n          "9fhQBbumKEFuXtMBDw8AaQyAjCorLGJQiS3skWZdQyQD"\n        ],\n        [\n          "receipt",\n          "5UMjPaUJBRH7cnDqcpRSYE4roz7p7RVdhoEs5WBELpsm9enA7JzjvnGGrmWbkr3midzsfvAD5PK2dmV9whAoCh1t"\n        ]\n      ],\n      "status_of": [\n        "4B18b3zRxVdZiYy3RhXgd2pH7F3r7BmAGQD6PeVDcgNsKnXCiNJ3GVQjcDYbtRJRSggnbNRkezjRPmrpxZS8HDhy",\n        "3C8WvK66r8jcYMj4WFgTRHh7oEazdUz4xRoZsziem16hS5MB5w33ii1uPajBtRqypi5Vm1Tn4pBVsRmSTmHwJGz1"\n      ],\n      "facts": {\n        "deposit_lamports": 7900000000,\n        "deposit_path": "2.2",\n        "entry_slot": 479852691,\n        "candidate_a_slot": 479815622,\n        "candidate_b_slot": 479878649,\n        "candidate_a_link": "contradicted",\n        "candidate_b_link": "unresolved"\n      }\n    }\n  },\n  "sources": {\n    "stake_reference": "https://github.com/solana-program/stake-pool/blob/600c4a92286a7ec06404cc03172c10269068396a/program/src/instruction.rs",\n    "stake_processor": "https://github.com/solana-program/stake-pool/blob/600c4a92286a7ec06404cc03172c10269068396a/program/src/processor.rs",\n    "stake_release": "https://github.com/solana-program/stake-pool/releases/tag/program%40v2.2.0",\n    "stake_release_binary_sha256": "40ff077967f1616ea2e14088dbb13c918a93f185ea1a60f87b8025f198f844c7",\n    "stake_program_last_upgrade_slot": 469669929,\n    "deposit": "https://explorer.solana.com/tx/5rX1zsoVmv7CD3mFYPcpfx6YGhGHNCFdk5HHx2K6ohkAKrwGQkyywH4SCPJDFFAfB2FVFJp4Sukkbv4eQJ2PE5Mh",\n    "withdrawal": "https://explorer.solana.com/tx/2uEBbnAoU7Dr3ZRA26hZas8FUrrTCoUa5DxBNWMAuCuoPYkqt8kH1AQ9BmFTXKE9ap9GDV83mqfT3RTuAhk3UWrU",\n    "deposit-sol_rpc_capture_sha256": "22c5d7b5a2a26c474fca08337a6d9724e6edec701e969273f27a7a641735803c",\n    "withdraw-sol_rpc_capture_sha256": "0c1571f09487ab509bd26bedcf06afa4456805679bb1278b4c16a8a7f28445f5",\n    "privacy_program_reference": "https://github.com/Privacy-Cash/privacy-cash/blob/f79b82ffccdbdc086da80dc18a3d99f43b5aa52c/anchor/programs/zkcash/src/lib.rs",\n    "privacy_public_inputs": "https://github.com/Privacy-Cash/privacy-cash/blob/f79b82ffccdbdc086da80dc18a3d99f43b5aa52c/circuits/transaction2.circom#L8",\n    "privacy_rpc_sources": [\n      "https://api.mainnet-beta.solana.com",\n      "https://solana-rpc.publicnode.com"\n    ],\n    "privacy_deposit": "https://explorer.solana.com/tx/5UMjPaUJBRH7cnDqcpRSYE4roz7p7RVdhoEs5WBELpsm9enA7JzjvnGGrmWbkr3midzsfvAD5PK2dmV9whAoCh1t",\n    "privacy_deposit_rpc_capture_sha256": "843c7163749ade8ba3c404b056d711516f95ffaa1f4d8296cfd5814f63941727",\n    "privacy_withdrawal-earlier": "https://explorer.solana.com/tx/4B18b3zRxVdZiYy3RhXgd2pH7F3r7BmAGQD6PeVDcgNsKnXCiNJ3GVQjcDYbtRJRSggnbNRkezjRPmrpxZS8HDhy",\n    "privacy_withdrawal-earlier_rpc_capture_sha256": "a1a2aa7b1e6e08239a85b8e3b02aaa8b9466a4472dd8db45bfb66cc044ca9391",\n    "privacy_withdrawal": "https://explorer.solana.com/tx/3C8WvK66r8jcYMj4WFgTRHh7oEazdUz4xRoZsziem16hS5MB5w33ii1uPajBtRqypi5Vm1Tn4pBVsRmSTmHwJGz1",\n    "privacy_withdrawal_rpc_capture_sha256": "61f5ec07587789538443e4f6c974448e7b8952c9ec26d60c1c5a9fca340db0dd"\n  }\n}')
