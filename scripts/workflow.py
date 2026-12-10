"""Run the local ranking and evidence workflow in LangGraph."""

import argparse
import json
import math
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context

from anadu import verify_replay


ROOT = Path(__file__).resolve().parents[1]
MARKETS = ("Spot", "Perps", "Prediction")


class Review(TypedDict, total=False):
    market: str
    case: dict
    weights: dict
    ranked: list[dict]
    proofs: list[dict]
    steps: list[str]


def load_tape(state):
    data = json.loads((ROOT / "model" / "cases.json").read_text(encoding="utf-8"))
    case = next((item for item in data if item["market"] == state["market"]), None)
    if case is None:
        raise ValueError("Select Spot, Perps, or Prediction.")
    return {"case": case, "weights": json.loads((ROOT / "model" / "weights.json").read_text(encoding="utf-8")), "steps": ["load_tape"]}


def rank(state):
    model = state["weights"]
    scored = []
    for candidate in state["case"]["candidates"]:
        z = model["intercept"] + sum((value - mean) * coefficient / scale for value, mean, scale, coefficient in zip(candidate["vector"], model["mean"], model["scale"], model["coefficient"], strict=True))
        score = 1 / (1 + math.exp(-z)) if z >= 0 else math.exp(z) / (1 + math.exp(z))
        scored.append({**candidate, "score": score})
    return {"ranked": sorted(scored, key=lambda item: (-item["score"], item["actor"])), "steps": [*state["steps"], "rank"]}


def attach_receipts(state):
    ranked = []
    for row in state["ranked"]:
        if any(item["time"] > row["cut"] for item in row["before"]) or any(item["time"] <= row["cut"] for item in row["after"]):
            raise ValueError("Evidence crossed the replay cutoff.")
        links = ["https://explorer.solana.com/tx/" + item["signature"] for item in row["before"] if item["signature"]]
        ranked.append({**row, "receipt_links": links})
    return {"ranked": ranked, "steps": [*state["steps"], "attach_receipts"]}


def check_replay_evidence(state):
    return {"proofs": verify_replay(state["case"]), "steps": [*state["steps"], "check_replay_evidence"]}


builder = StateGraph(Review)
for node in (load_tape, rank, attach_receipts, check_replay_evidence):
    builder.add_node(node.__name__, node)
builder.add_edge(START, "load_tape")
builder.add_edge("load_tape", "rank")
builder.add_edge("rank", "attach_receipts")
builder.add_edge("attach_receipts", "check_replay_evidence")
builder.add_edge("check_replay_evidence", END)
graph = builder.compile()


def review(market):
    with tracing_context(enabled=False):
        run = graph.invoke({"market": market})
    return {**run["case"], "agent": "anadu", "candidates": run["ranked"], "steps": run["steps"], "proofs": run["proofs"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("market", choices=MARKETS)
    args = parser.parse_args()
    run = review(args.market)
    print(json.dumps({"agent": run["agent"], "market": run["market"], "steps": run["steps"],
                      "candidates": len(run["candidates"]), "top": run["candidates"][:2], "proofs": run["proofs"]}, indent=2))
