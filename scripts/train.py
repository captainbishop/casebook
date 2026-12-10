"""Fit and evaluate a shared execution-activity ranker on frozen public tapes."""

import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import datetime, timezone
import gzip
import hashlib
import json
from math import log1p
from pathlib import Path

from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score
from sklearn.preprocessing import StandardScaler

from market import market_brief
from benchmark import replay_benchmark


ROOT = Path(__file__).resolve().parents[1]
MARKETS = ("Spot", "Perps", "Prediction")
PAST_FILLS = 40
FUTURE_FILLS = 24
MIN_PAST = 18
MIN_NOTIONAL = 25
FEATURES = (
    "log_fills", "log_usd", "share_of_turnover", "recent_share", "distance_since_fill",
    "log_seconds_since_fill", "signed_imbalance", "log_tape_seconds", "is_spot", "is_perps", "is_prediction",
)


def summarize(tape, history, future):
    past = defaultdict(list)
    outcomes = defaultdict(list)
    for i, row in enumerate(history):
        past[row["actor"]].append((i, row))
    for row in future:
        outcomes[row["actor"]].append(row)
    tape_volume = sum(row["usd"] for row in history)
    cut = history[-1]["time"]
    span = cut - history[0]["time"]
    recent_index = len(history) * 2 // 3
    examples = []
    for actor, actions in past.items():
        usd = sum(row["usd"] for _, row in actions)
        if usd < 5:
            continue
        past_fills = [row for _, row in actions]
        distance = (len(history) - actions[-1][0] - 1) / len(history)
        following = outcomes.get(actor, [])
        follow_usd = sum(row["usd"] for row in following)
        threshold = max(MIN_NOTIONAL, 0.25 * usd)
        vector = [
            log1p(len(actions)), log1p(usd), usd / tape_volume,
            sum(row["usd"] for i, row in actions if i >= recent_index) / usd,
            distance, log1p(cut - past_fills[-1]["time"]),
            sum(row["direction"] * row["usd"] for row in past_fills) / usd,
            log1p(span), *[int(tape["market"] == market) for market in MARKETS],
        ]
        examples.append({
            "market": tape["market"], "tape": tape["id"], "name": tape["name"], "role": tape["role"],
            "actor": actor, "cut": cut, "end": future[-1]["time"], "vector": vector, "recent_usd": usd,
            "future_usd": follow_usd, "threshold": threshold, "outcome": int(follow_usd >= threshold),
            "before": past_fills[-4:], "after": following[:4], "future_count": len(future),
            "history_count": len(history), "source": tape["source"],
        })
    return examples


def build_examples(snapshot):
    groups = {}
    for tape in snapshot["tapes"]:
        records = tape["records"]
        times = [row["time"] for row in records]
        cuts = set()
        for i in range(MIN_PAST - 1, len(records) - FUTURE_FILLS, 12):
            cut = bisect_right(times, times[i])
            if cut + FUTURE_FILLS <= len(records):
                cuts.add(cut)
        rows = []
        for cut in sorted(cuts):
            end = bisect_right(times, times[cut + FUTURE_FILLS - 1])
            rows.extend(summarize(tape, records[max(0, cut - PAST_FILLS):cut], records[cut:end]))
        if rows:
            groups[tape["id"]] = rows
    return groups


def split_examples(groups):
    train, test, held_out = [], [], []
    for market in MARKETS:
        eligible = [key for key, rows in groups.items() if rows[0]["market"] == market]
        if len(eligible) < 2:
            raise ValueError(f"{market} needs at least two eligible tapes for a venue-specific holdout")
        ordered = sorted(eligible, key=lambda key: hashlib.sha256(key.encode()).hexdigest())
        cutoff = max(1, len(ordered) // 3)
        held_out.extend(ordered[:cutoff])
        for key in ordered[:cutoff]:
            test.extend(groups[key])
        held_out_actors = {row["actor"] for row in test if row["market"] == market}
        for key in ordered[cutoff:]:
            train.extend(row for row in groups[key] if row["actor"] not in held_out_actors)
    if {row["market"] for row in train} != set(MARKETS):
        raise ValueError("Each family needs non-overlapping training candidates")
    return train, test, held_out


def measurements(rows, key):
    grouped = defaultdict(list)
    for row in rows:
        grouped[(row["tape"], row["cut"])].append(row)
    precision = []
    for members in grouped.values():
        picked = sorted(members, key=lambda row: (-row[key], row["actor"]))[:5]
        precision.append(sum(row["outcome"] for row in picked) / len(picked))
    y = [row["outcome"] for row in rows]
    return {
        "average_precision": float(average_precision_score(y, [row[key] for row in rows])) if sum(y) else None,
        "top5_precision": sum(precision) / len(precision),
        "positive_rate": sum(y) / len(y), "rows": len(rows), "checkpoints": len(grouped),
    }


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=True, allow_nan=False) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "model" / "fills.json.gz")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    with gzip.open(args.data, "rt", encoding="utf-8") as stream:
        snapshot = json.load(stream)
    groups = build_examples(snapshot)
    benchmark_file = args.data.with_name("spot-benchmark.json")
    benchmark_bytes = benchmark_file.read_bytes() if benchmark_file.is_file() else None
    benchmark_capture = json.loads(benchmark_bytes) if benchmark_bytes else None
    train, test, held_out = split_examples(groups)
    xs = [row["vector"] for row in train]
    ys = [row["outcome"] for row in train]
    counts = Counter(row["market"] for row in train)
    weights = [len(train) / (len(MARKETS) * counts[row["market"]]) for row in train]
    scaler = StandardScaler().fit(xs, sample_weight=weights)
    classifier = LogisticRegression(alpha=2.0, max_iter=500, random_state=42)
    classifier.fit(scaler.transform(xs), ys, sample_weight=weights)
    scores = classifier.predict_proba(scaler.transform([row["vector"] for row in test]))[:, 1]
    for row, score in zip(test, scores):
        row["score"] = float(score)
        row["recency"] = -row["vector"][4]

    metrics = {}
    examples = []
    market_tapes = {market: [item for item in snapshot["tapes"] if item["market"] == market and item["records"]] for market in MARKETS}
    for market in ("All", *MARKETS):
        evaluation = [row for row in test if market == "All" or row["market"] == market]
        metrics[market] = {name: measurements(evaluation, key) for name, key in (("model", "score"), ("recency", "recency"), ("turnover", "recent_usd"))}
        if market == "All":
            continue
        windows = defaultdict(list)
        for row in evaluation:
            windows[(row["tape"], row["cut"])].append(row)
        selected = max(windows.values(), key=lambda rows: (len(rows), rows[0]["cut"], rows[0]["tape"]))
        latest = selected[0]
        tape = next(item for item in market_tapes[market] if item["id"] == latest["tape"])
        history = [row for row in tape["records"] if row["time"] <= latest["cut"]][-latest["history_count"]:]
        examples.append({
            "market": market, "name": latest["name"], "cut": latest["cut"], "end": latest["end"], "source": latest["source"],
            "tape": latest["tape"], "future_count": latest["future_count"], "history_count": latest["history_count"],
            "history": history, "brief": market_brief(market, history),
            "candidates": sorted(selected, key=lambda row: (-row["score"], row["actor"])),
        })
        if market == "Spot" and benchmark_capture:
            benchmark = replay_benchmark(benchmark_capture, latest)
            if benchmark:
                examples[-1]["benchmark"] = benchmark

    weights_data = {
        "version": 1, "type": "standardized_logistic_regression", "features": FEATURES,
        "mean": scaler.mean_.tolist(), "scale": scaler.scale_.tolist(),
        "coefficient": classifier.coef_[0].tolist(), "intercept": float(classifier.intercept_[0]),
    }
    report = {
        "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "snapshot_at": snapshot.get("updated_at", snapshot["captured_at"]), "spot_plan": snapshot["spot_plan"],
        "snapshot_sha256": hashlib.sha256(args.data.read_bytes()).hexdigest(),
        "tapes": len(groups), "eligible_tapes": len(groups), "captured_tapes": sum(map(len, market_tapes.values())),
        "fills": sum(len(item["records"]) for item in snapshot["tapes"]),
        "train_rows": len(train), "test_rows": len(test), "held_out": held_out, "metrics": metrics,
        "sources": {market: {"tapes": len(tapes), "fills": sum(len(item["records"]) for item in tapes),
                             "held_out_participants": len({row["actor"] for row in test if row["market"] == market})}
                    for market, tapes in market_tapes.items()},
        "capture_errors": snapshot.get("errors", []),
        "definition": "A candidate records at least $25 and at least 25% of their recent observed fill turnover in the next 24 observed tape fills, including equal-timestamp fills at the end.",
    }
    if any("benchmark" in case for case in examples):
        report["spot_benchmark_sha256"] = hashlib.sha256(benchmark_bytes).hexdigest()
    (args.root / "model").mkdir(parents=True, exist_ok=True)
    (args.root / "web").mkdir(parents=True, exist_ok=True)
    write_json(args.root / "model" / "weights.json", weights_data)
    write_json(args.root / "model" / "report.json", report)
    web_data = {"report": report, "cases": examples}
    write_json(args.root / "model" / "cases.json", examples)
    (args.root / "web" / "training-data.js").write_text("window.CASEBOOK_TRAINING = " + json.dumps(web_data, ensure_ascii=True, allow_nan=False, separators=(",", ":")) + ";\n", encoding="utf-8")

    print(f'{report["fills"]:,} fills, {len(train):,} train rows, {len(test):,} held-out rows')
    for market, summary in metrics.items():
        print(market, json.dumps({name: {key: value for key, value in measured.items() if key in ("average_precision", "top5_precision", "rows")} for name, measured in summary.items()}))


if __name__ == "__main__":
    main()
