"""Check claims from finalized Solana receipts with Lean."""

import json
import os
import shutil
import subprocess
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context

from evidence import ROOT, receipt, valid_key


PROOF_FILE = ROOT / "proofs" / "Casebook.lean"
CHECKS = {
    "funding": ("Casebook.fundingContradictedIff", {"contradicted", "unresolved"}),
    "balance": ("Casebook.nativeBalancesReconcileIff", {"reconciled", "different"}),
}
CLAIM_THEOREMS = {
    "cutoff": "Casebook.cutoffVerifiedIff",
    "sum": "Casebook.signedSumVerifiedIff",
    "flow": "Casebook.flowVerifiedIff",
    "owner_count": "Casebook.ownerCountVerifiedIff",
    "route": "Casebook.routeVerifiedIff",
}


def run_lean(args, payload=""):
    lean = shutil.which(os.environ.get("CASEBOOK_LEAN") or "lean")
    if lean is None:
        return None, "Lean 4 is unavailable in this environment."
    try:
        response = subprocess.run(
            [lean, "--run", str(PROOF_FILE), *args],
            cwd=PROOF_FILE.parent, input=payload, capture_output=True,
            encoding="utf-8", errors="replace", timeout=15, check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None, "Lean could not complete the check."
    return response.stdout.strip(), None


def check_with_lean(kind, *values):
    theorem, statuses = CHECKS[kind]
    status, error = run_lean([kind, *(str(value) for value in values)])
    if error:
        return {"status": "unavailable", "reason": error}
    if status not in statuses:
        return {"status": "unavailable", "reason": "Lean did not return a recognized verdict."}
    return {"status": status, "checker": "Lean 4", "theorem": theorem}


def check_claims(claims):
    """Run a batch of typed claims through the same Lean program as receipt checks."""
    output, error = run_lean(["claims"], json.dumps(claims, ensure_ascii=True, allow_nan=False) + "\n")
    if error:
        return [{"status": "unavailable", "reason": error} for _ in claims]
    try:
        statuses = json.loads(output)
    except json.JSONDecodeError:
        statuses = None
    if (not isinstance(statuses, list) or len(statuses) != len(claims)
            or any(status not in ("verified", "contradicted", "unresolved") for status in statuses)):
        return [{"status": "unavailable", "reason": "Lean did not return recognized verdicts."} for _ in claims]
    return [{"status": status, "checker": "Lean 4", "theorem": CLAIM_THEOREMS[claim["kind"]]}
            for claim, status in zip(claims, statuses, strict=True)]


class Verification(TypedDict, total=False):
    signatures: list[str]
    receipts: list[dict]
    result: dict


def load_receipts(state: Verification):
    signatures = state["signatures"]
    if any(not valid_key(signature, 64) for signature in signatures):
        raise ValueError("Enter a valid Solana transaction signature.")
    if len(signatures) == 2 and signatures[0] == signatures[1]:
        raise ValueError("Enter two different transaction signatures.")
    return {"receipts": [receipt(signature) for signature in signatures]}


def verify_receipt_balances(record):
    totals = record.get("balance_totals")
    if totals is None:
        return {"status": "unavailable", "reason": "The receipt lacks a complete set of native SOL balances and a fee."}
    return check_with_lean("balance", totals["opening"], totals["closing"], totals["fee"])


def verify_funding_pair(source, target):
    receipts = [{"signature": event["signature"], "slot": str(event["slot"]),
                 "success": event["success"], "source": event["source"]} for event in (source, target)]
    if source["success"] and target["success"]:
        verdict = check_with_lean("funding", source["slot"], target["slot"])
    else:
        verdict = {"status": "unavailable", "reason": "This check requires two successful finalized transactions."}
    return {**verdict, "receipts": receipts}


def verify_observations(state: Verification):
    receipts = state["receipts"]
    if len(receipts) == 1:
        record = receipts[0]
        return {"result": {**record, "balance_check": verify_receipt_balances(record)}}
    return {"result": verify_funding_pair(*receipts)}


builder = StateGraph(Verification)
builder.add_sequence([load_receipts, verify_observations])
builder.add_edge(START, "load_receipts")
builder.add_edge("verify_observations", END)
graph = builder.compile()


def inspect_receipt(signature):
    with tracing_context(enabled=False):
        return graph.invoke({"signatures": [signature]})["result"]


def check_funding_timing(source_signature, target_signature):
    with tracing_context(enabled=False):
        return graph.invoke({"signatures": [source_signature, target_signature]})["result"]
