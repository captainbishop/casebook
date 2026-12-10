import gzip
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from evidence import recent_funding
from train import build_examples, split_examples, summarize
from workflow import review


class CasebookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with gzip.open(ROOT / "model" / "fills.json.gz", "rt", encoding="utf-8") as stream:
            cls.snapshot = json.load(stream)

    def test_outcomes_cannot_change_features(self):
        spot = next(case for case in review_cases() if case["market"] == "Spot")
        tape = next(item for item in self.snapshot["tapes"] if item["id"] == spot["tape"])
        history = [row for row in tape["records"] if row["time"] <= spot["cut"]][-spot["history_count"]:]
        later = [row for row in tape["records"] if spot["cut"] < row["time"] <= spot["end"]]
        target = spot["candidates"][0]["actor"]
        low = summarize(tape, history, [{**row, "actor": target, "usd": 0.01} for row in later])
        high = summarize(tape, history, [{**row, "actor": target, "usd": 100_000} for row in later])
        self.assertEqual([row["vector"] for row in low], [row["vector"] for row in high])
        self.assertEqual(next(row for row in low if row["actor"] == target)["outcome"], 0)
        self.assertEqual(next(row for row in high if row["actor"] == target)["outcome"], 1)

    def test_tape_and_actor_holdouts(self):
        train, test, held_out = split_examples(build_examples(self.snapshot))
        self.assertEqual(set(row["tape"] for row in test), set(held_out))
        self.assertTrue(set(row["tape"] for row in train).isdisjoint(held_out))
        self.assertTrue({(row["market"], row["actor"]) for row in train}.isdisjoint({(row["market"], row["actor"]) for row in test}))
        for row in train + test:
            self.assertTrue(all(fill["time"] <= row["cut"] for fill in row["before"]))
            self.assertTrue(all(fill["time"] > row["cut"] for fill in row["after"]))

    def test_saved_weights_reproduce_all_three_replays(self):
        for case in review_cases():
            checked = review(case["market"])
            self.assertEqual(checked["steps"], ["load_tape", "rank", "attach_receipts", "check_replay_evidence"])
            self.assertTrue(checked["candidates"])
            for stored, computed in zip(case["candidates"], checked["candidates"], strict=True):
                self.assertEqual(stored["actor"], computed["actor"])
                self.assertAlmostEqual(stored["score"], computed["score"], places=12)

    def test_funding_path_respects_cutoff_and_strict_hop_order(self):
        seed = "H9bSW2VTrRU7LuT5Zo5XEx3uuGhLDTeAJdEUxQX39314"
        parent = "EkXxonwVB27DoBqSEnYYjNPmF83trANHNZkq6ffkRA62"
        ancestor = "5vPNE6VFyXmCmzmWotdxmRk57LEWiXxuAfZL3hKbi2LH"

        def event(sig, slot, source, destination):
            transfer = {"asset": "SOL", "source": source, "destination": destination, "atomic": "1000", "path": "1"}
            return {"signature": sig, "slot": slot, "time": 123, "source": "ledger", "transfers": [transfer]}

        receipts = {
            "anchor": {"slot": 90}, "direct": event("direct", 80, parent, seed),
            "earlier": event("earlier", 60, ancestor, parent), "same_slot": event("same_slot", 80, ancestor, parent),
            "late": event("late", 100, ancestor, seed),
        }

        def history(_method, parameters):
            address, options = parameters
            if address == seed:
                self.assertEqual(options["before"], "anchor")
                signatures = ["late", "direct"]
            else:
                self.assertEqual(options["before"], "direct")
                signatures = ["same_slot", "earlier"]
            return [{"signature": sig, "slot": receipts[sig]["slot"], "err": None} for sig in signatures]

        with patch("evidence.rpc", history), patch("evidence.receipt", receipts.__getitem__):
            result = recent_funding(seed, depth=2, before="anchor")
        self.assertEqual([(row["hop"], row["signature"]) for row in result["edges"]], [(1, "direct"), (2, "earlier")])


def review_cases():
    return json.loads((ROOT / "model" / "cases.json").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
