import json
import os
from pathlib import Path
import runpy
import shutil
import sys
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from anadu import verify_agent_claim, verify_replay
from workflow import review


BENCHMARK = runpy.run_path(str(ROOT / "model/protocol-benchmark/casebook-protocol-benchmark.py"))
FIXTURE = BENCHMARK["FIXTURE"]
HAS_LEAN = shutil.which(os.environ.get("CASEBOOK_LEAN") or "lean")


class AnaduTests(unittest.TestCase):
    @unittest.skipUnless(HAS_LEAN, "Lean 4 is unavailable")
    def test_market_review_checks_replay_claims_with_lean(self):
        for market in ("Spot", "Perps", "Prediction"):
            with self.subTest(market=market):
                result = review(market)
                self.assertEqual(result["agent"], "anadu")
                self.assertEqual([p["status"] for p in result["proofs"]], ["verified", "verified"])
                self.assertTrue(all(p["checker"] == "Lean 4" and p["evidence"]["fill_ids"]
                                    for p in result["proofs"]))

    @unittest.skipUnless(HAS_LEAN, "Lean 4 is unavailable")
    def test_replay_rejects_an_incorrect_amount_and_post_cutoff_fill(self):
        cases = json.loads((ROOT / "model/cases.json").read_text(encoding="utf-8"))
        spot = next(case for case in cases if case["market"] == "Spot")
        spot["history"][0]["time"] = spot["cut"] + 1
        spot["brief"]["figures"]["net_buy_usd"] = 1000.00
        self.assertEqual([p["status"] for p in verify_replay(spot)], ["contradicted", "contradicted"])

    def test_replay_keeps_evidence_available_without_lean(self):
        with patch.dict(os.environ, {"CASEBOOK_LEAN": str(ROOT / "missing-lean.exe")}):
            result = review("Prediction")
        self.assertEqual([p["status"] for p in result["proofs"]], ["unavailable", "unavailable"])
        self.assertTrue(result["candidates"] and result["history"])

    @unittest.skipUnless(HAS_LEAN, "Lean 4 is unavailable")
    def test_agent_receives_a_proof_only_after_reading_the_receipt(self):
        case = next(case for case in FIXTURE["cases"] if case["id"] == "stake-pool-entry")
        signature, = (sig for sig, receipt in FIXTURE["receipts"].items() if receipt["slot"] == 479872666)
        route = {"verify": {"kind": "route", "edges": [[signature, "2"], [signature, "3.0"]]}}
        turns = [route, {"tool": "receipt", "key": signature}, route, {"answer": {"visible_route": True}}]

        def choose(messages):
            turn = (len(messages) - 2) // 2
            if turn == 3:
                self.assertIn('"status":"verified"', messages[-1]["content"])
            return json.dumps(turns[turn])

        trial = BENCHMARK["exercise"](case, choose, FIXTURE, verify_agent_claim)
        proofs = [entry["proof"] for entry in trial["trace"] if "proof" in entry]
        self.assertEqual([p["status"] for p in proofs], ["unresolved", "verified"])
        self.assertEqual([edge["path"] for edge in proofs[1]["evidence"]], ["2", "3.0"])
        self.assertEqual(trial["status"], "answered")

    @unittest.skipUnless(HAS_LEAN, "Lean 4 is unavailable")
    def test_same_slot_is_unresolved_across_distinct_receipts(self):
        observed = {
            "first": {"success": True, "slot": 10, "transfers": [
                {"path": "0", "asset": "SOL", "source": "a", "destination": "b", "atomic": "100"}]},
            "next": {"success": True, "slot": 10, "transfers": [
                {"path": "0", "asset": "SOL", "source": "b", "destination": "c", "atomic": "50"}]},
        }
        claim = {"kind": "route", "edges": [["first", "0"], ["next", "0"]]}
        self.assertEqual(verify_agent_claim(claim, observed)["status"], "unresolved")
        observed["next"]["slot"] = 9
        self.assertEqual(verify_agent_claim(claim, observed)["status"], "contradicted")
        observed["next"]["slot"] = 11
        observed["next"]["transfers"][0]["asset"] = "different-mint"
        self.assertEqual(verify_agent_claim(claim, observed)["status"], "contradicted")

    @unittest.skipUnless(HAS_LEAN, "Lean 4 is unavailable")
    def test_balance_delta_checks_recipient_credit_against_the_receipt(self):
        signature, = (sig for sig, receipt in FIXTURE["receipts"].items() if receipt["slot"] == 479878649)
        evidence = {signature: FIXTURE["receipts"][signature]}
        claim = {"kind": "balance_delta", "signature": signature, "account": "7", "value": 2349450100}
        self.assertEqual(verify_agent_claim(claim, evidence)["status"], "verified")
        claim["value"] = 2363723130
        self.assertEqual(verify_agent_claim(claim, evidence)["status"], "contradicted")
