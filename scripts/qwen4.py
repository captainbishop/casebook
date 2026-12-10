"""Prepare grounded examples for Qwen4 and score saved answers without a hosted API."""

import argparse
from decimal import Decimal
import gzip
import hashlib
import json
from pathlib import Path

from market import prediction_brief


ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "model" / "qwen4"
SYSTEM = (
    'Judge the claim using only the two evidence cards. Use "supported" if the evidence establishes the claim, '
    '"contradicted" if it establishes the opposite, and "insufficient" if it leaves the claim open. '
    'Reply with JSON containing "verdict", "citations" (the minimum set of card IDs needed), '
    '"value" (the requested number, or null if unknown), and a one-sentence "explanation". '
    'Use the displayed USD amounts and round to cents. Return counts as whole numbers.'
)


def price(fills, direction):
    return sum((Decimal(str(f["usd"])) for f in fills if f["direction"] == direction), Decimal(0)).quantize(Decimal("0.01"))


def example(case_id, group, scope, first, second, question, verdict, evidence, value, explanation, sources):
    ids = ["E1", "E2"]
    if hashlib.sha256(case_id.encode()).digest()[0] % 2:
        ids.reverse()
    cards = sorted([(ids[0], first), (ids[1], second)])
    prompt = scope + "\n" + "\n".join(key + " " + content for key, content in cards) + "\n" + question
    expected = {"verdict": verdict, "citations": sorted(ids[i] for i in evidence), "value": value, "explanation": explanation}
    return {"id": case_id, "group": group, "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
            "sources": sources, "expected": expected}


def cases_for(tape, rows, window, held):
    family = tape["market"]
    scope = f'{family} / {tape["name"]}. This recorded window contains {len(rows)} fills.'
    sources = {"endpoint": tape["source"], "fill_ids": [f["id"] for f in rows],
               "signatures": sorted({f["signature"] for f in rows if f["signature"]})}
    if family == "Prediction":
        contract = prediction_brief(rows)["figures"].get("contract")
        if contract is None:
            return []
        trades = [f for f in rows if f["instrument"] in {f"{contract} YES", f"{contract} NO", f"{contract} ?"}]
        owners = sorted({f["actor"] for f in trades})
        aliases = {owner: "owner-" + str(i + 1) for i, owner in enumerate(owners)}
        midpoint = (len(trades) + 1) // 2
        def names(half):
            return ", ".join(sorted({aliases[f["actor"]] for f in half})) or "none"
        first = f"First part of the sampled fills for {contract}. Observed position owners: {names(trades[:midpoint])}."
        second = f"Second part, same contract and alias mapping. Observed position owners: {names(trades[midpoint:])}. History is limited to sampled owners."
        threshold = "exactly one distinct position owner" if window == 0 else "at least two distinct position owners"
        question = (f"A researcher counts {threshold} across these samples. Check the claim and return the distinct count."
                    if held else f"Does this sampled contract have {threshold}? Return the deduplicated count.")
        value, citations = len(owners), [0, 1]
        claim = value == 1 if window == 0 else value >= 2
        explain = f"The two lists contain {value} distinct position {'owner' if value == 1 else 'owners'}."
        unsupported = "A researcher claims these are the only traders on the entire venue. Assess the claim and give the venue-wide count if established."
        gap = "The sampled history leaves the total number of traders on the venue unknown."
    else:
        buys, sells = price(rows, 1), price(rows, -1)
        if family == "Spot":
            first = f"Reported pool purchases total USD {buys}. Reported sales total USD {sells}."
            second = "Coverage consists of reported sender addresses and pool executions. Beneficial ownership was not collected."
            question = ("The desk calls this window net buying. Check the sign and give purchases minus sales in USD."
                        if held else "Were purchases larger than sales? Return signed net buying in USD.")
            value, citations = float(buys - sells), [0]
            explain = f"Subtracting reported sales from purchases gives USD {value:,.2f} of signed flow."
            unsupported = "A researcher claims one controller directed every trader in this pool. Assess the claim and give the controller count if established."
            gap = "Trade direction and a reported sender do not establish common control."
        else:
            largest = max(sorted({f["actor"] for f in rows}), key=lambda a: sum(f["usd"] for f in rows if f["actor"] == a))
            dominant = [f for f in rows if f["actor"] == largest]
            total = buys - sells
            top = price(dominant, 1) - price(dominant, -1)
            first = f"All recorded taker flow totals USD {total} signed. Positive is long-directed."
            second = f"The largest taker by turnover contributes USD {top} signed. Position states before and after the fills were not collected."
            question = ("After removing the largest taker, the remaining flow favors longs. Check the claim and give signed remaining USD."
                        if held else "Is the remaining taker flow positive after excluding the largest subaccount? Give signed USD.")
            value, citations = float(total - top), [0, 1]
            explain = f"Removing that taker's signed contribution leaves USD {value:,.2f}."
            unsupported = "A researcher claims a taker opened a new short position. Assess the claim and give the number of newly opened shorts if established."
            gap = "Opening versus closing a position requires position state around the fills."
        claim = value > 0
    prefix = f'{tape["id"]}/{window}'
    return [
        example(prefix + "/flow", tape["id"], scope, first, second, question, "supported" if claim else "contradicted",
                citations, value, explain, sources),
        example(prefix + "/scope", tape["id"], scope, first, second, unsupported, "insufficient", [1], None, gap, sources),
    ]


def build():
    with gzip.open(ROOT / "model" / "fills.json.gz", "rt", encoding="utf-8") as f:
        capture = json.load(f)
    held = set(json.loads((ROOT / "model" / "report.json").read_text(encoding="utf-8"))["held_out"])
    held_records = [r for t in capture["tapes"] if t["id"] in held for r in t["records"]]
    held_sigs = {r["signature"] for r in held_records if r["signature"]}
    held_ids = {r["id"] for r in held_records}
    train, evaluation = [], []
    for tape in capture["tapes"]:
        is_test = tape["id"] in held
        rows = [r for r in tape["records"] if is_test or (r["signature"] not in held_sigs and r["id"] not in held_ids)]
        windows = [rows[:16]]
        if len(rows) >= 32:
            windows.append(rows[-16:])
        for idx, group in enumerate(windows):
            if group:
                target = evaluation if is_test else train
                target.extend(cases_for(tape, group, idx, is_test))
    return train, evaluation


def write_lines(path, rows):
    path.write_text("".join(json.dumps(row, ensure_ascii=True, allow_nan=False) + "\n" for row in rows), encoding="utf-8")


def prepare(dest):
    train, evaluation = build()
    dest.mkdir(parents=True, exist_ok=True)
    write_lines(dest / "train.jsonl", ({"messages": [*x["messages"], {"role": "assistant", "content": json.dumps(x["expected"])}]} for x in train))
    write_lines(dest / "questions.jsonl", ({k: v for k, v in x.items() if k != "expected"} for x in evaluation))
    write_lines(dest / "answer-key.jsonl", ({"id": x["id"], **x["expected"]} for x in evaluation))
    train_groups = {x["group"] for x in train}
    eval_groups = {x["group"] for x in evaluation}
    print(f"{len(train)} supervised examples across {len(train_groups)} source groups. "
          f"{len(evaluation)} evaluation questions across {len(eval_groups)} held-out groups.")


def parse_reply(raw):
    if not isinstance(raw, str):
        return {}, "invalid"
    final = raw.rsplit("</think>", 1)[-1].strip()
    lines = final.splitlines()
    wrapped = len(lines) >= 3 and lines[0].strip().lower() in ("```json", "```") and lines[-1].strip() == "```"
    if wrapped:
        final = "\n".join(lines[1:-1])
    try:
        answer = json.loads(final)
    except (json.JSONDecodeError, RecursionError):
        return {}, "invalid"
    if not isinstance(answer, dict):
        return {}, "invalid"
    return answer, "fenced_json" if wrapped else "bare_json"


def score(evaluation, results):
    expected = {x["id"]: x["expected"] for x in evaluation}
    tested, passed = set(), 0
    details = []
    formats = {"bare_json": 0, "fenced_json": 0, "invalid": 0, "structured_input": 0}
    strict_passed = 0
    for row in results:
        key = row["id"]
        if key not in expected or key in tested:
            raise ValueError("Unknown or duplicate question ID: " + str(key))
        tested.add(key)
        truth = expected[key]
        if "raw" in row:
            row, form = parse_reply(row["raw"])
        else:
            form = "structured_input"
        formats[form] += 1
        value = row.get("value")
        target = truth["value"]
        match = (value is None if target is None else type(value) in (int, float) and value == target)
        refs = row.get("citations")
        checks = {"verdict": row.get("verdict") == truth["verdict"],
                  "citations": isinstance(refs, list) and all(isinstance(ref, str) for ref in refs) and sorted(refs) == truth["citations"],
                  "value": "value" in row and match}
        correct = all(checks.values())
        passed += correct
        strict_passed += form == "bare_json" and correct
        details.append({"id": key, **checks, "format": form})
    return {"supplied": len(tested), "available": len(evaluation), "all_three_correct": passed,
            "bare_json_and_all_three_correct": strict_passed, "formats": formats, "details": details}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_subparsers(dest="operation", required=True)
    prepare_cmd = action.add_parser("prepare")
    prepare_cmd.add_argument("--output", type=Path, default=DEST)
    action.add_parser("prompt").add_argument("id")
    score_cmd = action.add_parser("score")
    score_cmd.add_argument("responses", type=Path)
    score_cmd.add_argument("--answer-key", type=Path, help="Use a separate held-out JSONL answer key.")
    args = parser.parse_args()
    if args.operation == "prepare":
        prepare(args.output)
    else:
        if args.operation == "score" and args.answer_key:
            key = [json.loads(line) for line in args.answer_key.read_text(encoding="utf-8").splitlines() if line.strip()]
            tests = [{"id": item["id"], "expected": item} for item in key]
        else:
            _, tests = build()
        if args.operation == "prompt":
            row = next((x for x in tests if x["id"] == args.id), None)
            if row is None:
                parser.error("Use a question ID from questions.jsonl.")
            print("\n\n".join(m["content"] for m in row["messages"]))
        else:
            submissions = [json.loads(line) for line in args.responses.read_text(encoding="utf-8").splitlines() if line.strip()]
            print(json.dumps(score(tests, submissions), indent=2))
