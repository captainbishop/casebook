"""Build chat rows and a held-out answer key from curated public case evidence."""

import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit

from qwen4 import write_lines


DATA = Path(__file__).resolve().parents[1] / "model" / "qwen4" / "case-replays"
SYSTEM = (
    "Judge the exact claim with the supplied public evidence. "
    'Use "supported" for an established claim, "contradicted" if the evidence establishes the opposite, '
    'and "insufficient" for an unresolved claim. Return one JSON object with verdict, citations '
    "(the minimum set of requested evidence-card IDs), value (the requested number or null), "
    "and a sentence explaining the limits of the finding."
)


def prepare(source, output):
    cases = json.loads(source.read_text(encoding="utf-8"))
    train, evaluation, answers, index = [], [], [], []
    groups = set()
    for case in cases:
        group = case["id"]
        if group in groups or case["split"] not in {"train", "evaluation"}:
            raise ValueError("Invalid or repeated case group: " + group)
        groups.add(group)
        cards = case["cards"]
        for doc in [case["anchor"], *(row["source"] for row in cards.values())]:
            if urlsplit(doc).scheme != "https" or not urlsplit(doc).hostname:
                raise ValueError("Invalid source: " + doc)
        seen = set()
        prompt = "\n".join([case["scope"], *(f'{key} {row["fact"]}' for key, row in cards.items())])
        for name, question, verdict, value, citations, explanation in case["tasks"]:
            if name in seen or sorted(set(citations)) != citations or not set(citations) <= set(cards):
                raise ValueError("Invalid task ID or citations: " + name)
            if verdict not in {"supported", "contradicted", "insufficient"}:
                raise ValueError("Invalid verdict: " + verdict)
            seen.add(name)
            task_id = f"case-replay/{group}/{name}"
            answer = {"verdict": verdict, "citations": citations, "value": value, "explanation": explanation}
            messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt + "\n" + question}]
            if case["split"] == "train":
                train.append({"messages": [*messages, {"role": "assistant", "content": json.dumps(answer, ensure_ascii=True)}]})
            else:
                evaluation.append({"id": task_id, "messages": messages})
                answers.append({"id": task_id, **answer})
            index.append({"id": task_id, "split": case["split"], "case": group,
                          "anchor": case["anchor"], "evidence": {k: cards[k]["source"] for k in cards}})
    output.mkdir(parents=True, exist_ok=True)
    for name, rows in (("train.jsonl", train), ("questions.jsonl", evaluation),
                       ("answer-key.jsonl", answers), ("source-index.jsonl", index)):
        write_lines(output / name, rows)
    print(f"{len(train)} training examples and {len(answers)} case-group-held-out questions from {len(cases)} groups.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DATA)
    args = parser.parse_args()
    prepare(DATA / "cases.json", args.output)
