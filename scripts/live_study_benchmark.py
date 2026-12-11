"""Compare Qwen4 and Anadu on finalized receipts with live evidence reads."""

import argparse
import json
from pathlib import Path
import sqlite3
from zipfile import BadZipFile

from anadu_study import live_generator, read_tool, study


CASES = (
    {
        "id": "receipt-before-token-program-upgrade",
        "signature": "5koiuFqbzWExz54bdeQyKhfTxLGsRwjG9m7vCYTiNLxZvkKjmCvGhnWYKn8w59DDHdB9dBa3NZFpNfQX77WdWTky",
        "question": "Find the checked token transfer in the receipt. Give its program, instruction path and RPC "
                    "instruction type. Is the receipt earlier than the currently observed deployment? "
                    "Use a JSON boolean for predates_deployment.",
        "read": {"path": "6.0"},
        "expected": {"program": "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb", "path": "6.0",
                     "kind": "transferChecked", "predates_deployment": True},
    },
    {
        "id": "token-balance-difference",
        "signature": "5rDXC5sZ974hJ7cjg8LCLbKUk8GCc6u2HQi1NamUZijLdFKxLWZk7DYgcnH1PUT21ffJsfgBCYKHnZKaDLUHf4qr",
        "question": "Read the token balances. Give the mint, the source's signed delta, the destination's "
                    "signed delta and the absolute debit minus the credit. Use decimal strings in atomic units.",
        "read": {"offset": 0},
        "expected": {"mint": "8RVBk8vxLiUHueLUW1f4izFVqN3nWippLhkohKg6EGkS", "source_delta": "-26925492",
                     "destination_delta": "26117727", "debit_minus_credit": "807765"},
    },
    {
        "id": "nested-swap",
        "signature": "4wYyU8bj66tXBUvbRJhrTJ621b4mY4CaDvMwHH2rpa9wHPctLAVoF4sbe12qnJuFPkxiVu8ojboQm4HTqvbnGTD1",
        "question": "Find the nested Meteora swap. Give its program address, the published instruction name, "
                    "the instruction path, and the recorded parent path. Use strings for both paths.",
        "read": {"path": "1.7"},
        "expected": {"program": "LBUZKhRxPF3XUpBCjp4YzTKgLccjZhTSDM9YuVaPwxo",
                     "instruction": "swap2", "path": "1.7", "parent": "1"},
    },
)


def facts(case, observation):
    if case["id"] == "token-balance-difference":
        first, second = observation["balances"]["tokens"]["items"]
        if first["mint"] != second["mint"]:
            return {}
        debit, credit = sorted(int(row["delta_atomic"]) for row in (first, second))
        return {"mint": first["mint"], "source_delta": str(debit), "destination_delta": str(credit),
                "debit_minus_credit": str(-debit - credit)}
    row = observation["instruction"]
    if case["id"] == "receipt-before-token-program-upgrade":
        return {"program": row["program"], "path": row["path"], "kind": row["rpc_parsed"]["type"],
                "predates_deployment": observation["interface_status"] == "receipt_predates_deployment"}
    return {"program": row["program"], "instruction": row["decoded"]["instruction"],
            "path": row["path"], "parent": row["parent"]}


def checked_facts(case, observation):
    try:
        return facts(case, observation)
    except (KeyError, TypeError, ValueError):
        return {}


def preflight(cases):
    profiles, traces = {}, {}
    results = []
    for case in cases:
        try:
            observed = read_tool({"tool": "trace", "key": case["signature"], **case["read"]}, profiles, traces)
            matched = checked_facts(case, observed) == case["expected"]
            row = {"matched": matched, "source": observed["source"], "slot": observed["slot"]}
        except (LookupError, OSError, RuntimeError, ValueError, sqlite3.Error) as error:
            row = {"matched": False, "error": str(error)}
        results.append({"id": case["id"], **row})
    return results


def evaluate(cases, generate):
    measurements = []
    for case in cases:
        signature, expected = case["signature"], case["expected"]
        result = study(case["question"], {"signature": signature}, generate, answer_fields=expected)
        answer = result["answer"] or {}
        cited = set(result["evidence"])
        grounded = any(row.get("evidence") in cited and row["request"]["tool"] == "trace"
                       and row["request"]["key"] == signature
                       and checked_facts(case, row["result"]) == expected for row in result["observations"])
        wrong = [key for key, value in expected.items()
                 if type(answer.get(key)) is not type(value) or answer[key] != value]
        measurements.append({"id": case["id"], "status": result["status"], "pass": not wrong and grounded,
                             "incorrect_fields": wrong, "cited_required_facts": grounded,
                             "tool_reads": len(result["observations"])})
    return measurements


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preflight", action="store_true", help="Verify the evidence without loading a model.")
    mode.add_argument("--adapter", type=Path, help="Run Anadu with the saved adapter directory or ZIP.")
    mode.add_argument("--base", action="store_true", help="Run the pinned Qwen4 baseline with identical tools.")
    parser.add_argument("--context", type=int, default=8192)
    args = parser.parse_args()
    if args.context < 1024:
        parser.error("Use a context of at least 1024 tokens.")
    evidence = preflight(CASES)
    ready = all(row["matched"] for row in evidence)
    print(json.dumps({"phase": "evidence_preflight", "ready": ready, "cases": evidence}), flush=True)
    if not ready:
        parser.exit(1, "Resolve the evidence mismatches before scoring the model.\n")
    if args.preflight:
        return
    try:
        with live_generator(args.adapter, args.context) as (generate, checkpoint):
            results = evaluate(CASES, generate)
            print(json.dumps({"phase": "model", "checkpoint": checkpoint, "cases": results,
                              "passed": sum(row["pass"] for row in results), "total": len(results)}))
    except (BadZipFile, ImportError, KeyError, OSError, RuntimeError, ValueError) as error:
        parser.exit(1, f"Model phase did not complete: {error}\n")


if __name__ == "__main__":
    main()
