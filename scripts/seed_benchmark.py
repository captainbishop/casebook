"""Measure Casebook's read-only evidence retrieval from address and signature seeds."""

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
from time import monotonic, sleep
from urllib.error import HTTPError, URLError

from evidence import ROOT, RPC_URL, STAKE, receipt, rpc, valid_key


SUITE = ROOT / "model" / "seed-benchmark"
PAGE_SIZE = 24
MAX_PAGES = 12
MAX_RECEIPTS = 48
WITHDRAWAL_FIELDS = ("signature", "slot", "instruction_path", "raw_lamports", "source", "destination")


def read(trace, method, arguments, request):
    for attempt in range(2):
        tick = monotonic()
        event = {"method": method, "arguments": arguments}
        trace.append(event)
        try:
            result = request()
        except (LookupError, RuntimeError, URLError, TimeoutError, ValueError) as error:
            event["error"] = str(error)
            if not isinstance(error, HTTPError) or error.code != 429 or attempt == 1:
                raise
        else:
            event["outcome"] = "received"
            return result
        finally:
            event["elapsed_ms"] = round((monotonic() - tick) * 1000)
        sleep(2)


def read_receipt(trace, signature):
    return read(trace, "getTransaction", {"signature": signature, "commitment": "finalized"}, lambda: receipt(signature))


def stake_history(seed, trace):
    address = seed["address"]
    first, last = seed["first_slot"], seed["last_slot"]
    if not valid_key(address, 32) or not 0 <= first <= last:
        raise ValueError("Use a Solana address and a valid slot range.")
    before = None
    seen = {}
    reached_start = False
    for _ in range(MAX_PAGES):
        options = {"limit": PAGE_SIZE, "commitment": "finalized"}
        if before:
            options["before"] = before
        page = read(trace, "getSignaturesForAddress", [address, options],
                    lambda: rpc("getSignaturesForAddress", [address, options]))
        if not isinstance(page, list):
            raise RuntimeError("The provider did not return an address-history page.")
        if not page:
            break
        if any(a["slot"] < b["slot"] for a, b in zip(page, page[1:])):
            raise RuntimeError("The provider returned an unordered history page.")
        for row in page:
            if row["err"] is None and first <= row["slot"] <= last:
                seen[row["signature"]] = row["slot"]
        if page[-1]["slot"] < first:
            reached_start = True
            break
        if page[-1]["signature"] == before:
            raise RuntimeError("The history cursor did not advance.")
        before = page[-1]["signature"]
        if len(page) < PAGE_SIZE:
            break
    if len(seen) > MAX_RECEIPTS:
        raise RuntimeError("More matching signatures than the benchmark receipt budget.")
    withdrawals = []
    for signature, slot in seen.items():
        result = read_receipt(trace, signature)
        if result["slot"] != slot:
            raise RuntimeError("Receipt slot differs from the address index.")
        if result["success"]:
            for transfer in result["transfers"]:
                if transfer["program"] == STAKE and transfer["destination"] == address:
                    withdrawals.append({
                        "signature": signature, "slot": slot, "instruction_path": transfer["path"],
                        "source": transfer["source"], "destination": transfer["destination"],
                        "raw_lamports": int(transfer["atomic"]),
                    })
    return {"reached_start": reached_start, "matched_signatures": len(seen), "withdrawals": withdrawals,
            "gross_lamports": sum(row["raw_lamports"] for row in withdrawals)}


def retrieve(seed, trace):
    if "address" in seed:
        return stake_history(seed, trace)
    proof = read_receipt(trace, seed["signature"])
    result = {"slot": proof["slot"], "success": proof["success"], "source": proof["source"],
              "decoded_movements": len(proof["transfers"]), "transfers": proof["transfers"]}
    if "program" in seed:
        program = seed["program"]
        observed = program in proof["programs"]
        actions = [[row["path"], row["instruction"]] for row in proof["actions"] if row["program"] == program]
        result.update(program_observed=observed, actions=actions,
                      action_state="decoded" if actions else "unresolved" if observed else "program_not_observed")
    return result


def check(result, expected):
    comparisons = {}
    for key, value in expected.items():
        if key == "withdrawal_file":
            proof = json.loads((ROOT / "model" / value).read_text(encoding="utf-8"))
            def withdrawal_key(row):
                return tuple(row[field] for field in WITHDRAWAL_FIELDS)
            comparisons["withdrawals"] = Counter(map(withdrawal_key, proof)) == Counter(map(withdrawal_key, result["withdrawals"]))
            comparisons["crossed_start_slot"] = result["reached_start"]
        elif key == "transfer":
            candidates = [row for row in result["transfers"] if row["path"] == value["path"]]
            comparisons["transfer"] = len(candidates) == 1 and all(candidates[0].get(field) == v for field, v in value.items())
        else:
            comparisons[key] = result.get(key) == value
    return comparisons


def run():
    seeds = json.loads((SUITE / "seeds.json").read_text(encoding="utf-8"))
    results = []
    for seed in seeds:
        record = {"id": seed["id"], "seed": seed, "tool_calls": []}
        start = monotonic()
        try:
            record["observed"] = retrieve(seed, record["tool_calls"])
        except (LookupError, RuntimeError, URLError, TimeoutError, ValueError) as error:
            record.update(status="unavailable", reason=str(error))
        finally:
            record["elapsed_ms"] = round((monotonic() - start) * 1000)
        results.append(record)
    expected = json.loads((SUITE / "expected.json").read_text(encoding="utf-8"))
    for record in results:
        if "observed" in record:
            checks = check(record["observed"], expected[record["id"]])
            record.update(status="passed" if all(checks.values()) else "failed", checks=checks)
    return {"run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "rpc": RPC_URL,
            "tested_component": "Casebook read tools with deterministic retrieval", "model_called": False,
            "summary": dict(Counter(r["status"] for r in results)), "cases": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = run()
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for test in report["cases"]:
        print(f"{test['id']}: {test['status']} · {len(test['tool_calls'])} RPC calls · {test['elapsed_ms']} ms")
    print(json.dumps(report["summary"]))
    raise SystemExit(int(report["summary"].get("passed", 0) != len(report["cases"])))
