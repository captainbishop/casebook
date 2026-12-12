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

    def test_a_scoped_privacy_read_can_recover_from_leading_prose(self):
        exercise = BENCHMARK["exercise"]
        case = next(case for case in FIXTURE["cases"] if case["id"] == "privacy-gross-net-and-fees")
        tool, key = FIXTURE["expected"][case["id"]]["reads"][0]
        request = {"tool": tool, "key": key}
        reply = "I will read the protocol reference first.\n" + json.dumps(request)
        self.assertEqual(exercise(case, lambda _: reply, FIXTURE)["status"], "invalid_reply")

        def choose(messages):
            if len(messages) == 2:
                return reply
            self.assertEqual(json.loads(messages[-2]["content"]), request)
            self.assertTrue(messages[-1]["content"].startswith(f"Result from {tool}: "))
            return '{"answer": {}}'

        trial = exercise(case, choose, FIXTURE, recover_reads=True)
        self.assertEqual(trial["status"], "answered")
        self.assertTrue(trial["trace"][0]["found"])
        self.assertTrue(trial["trace"][0]["recovered"])
        self.assertFalse(BENCHMARK["grade"](trial, FIXTURE["expected"][case["id"]])["correct"])

    def test_reply_recovery_rejects_ambiguous_and_out_of_scope_actions(self):
        exercise = BENCHMARK["exercise"]
        case = next(case for case in FIXTURE["cases"] if case["id"] == "privacy-two-proposed-exits")
        tool, key = FIXTURE["expected"][case["id"]]["reads"][0]
        request = json.dumps({"tool": tool, "key": key})
        for payload in (request + "\n" + request, request + "\nMore text", f"[{request}]",
                        '{"tool": "protocol", "key": "outside-scope"}', '{"verify": {}}',
                        '{"answer": {}}', request[:-1] + ', "key": "duplicate"}'):
            with self.subTest(payload=payload):
                reply = "I will read the protocol reference first.\n" + payload
                trial = exercise(case, lambda _: reply, FIXTURE, recover_reads=True)
                self.assertEqual(trial["status"], "invalid_reply")
                self.assertEqual(len(trial["trace"]), 1)

    def test_one_retry_can_recover_an_invalid_or_premature_answer(self):
        case = next(case for case in FIXTURE["cases"] if case["id"] == "stake-pool-reversed-chronology")
        gold = FIXTURE["expected"][case["id"]]
        answer = json.dumps({"answer": gold["facts"]})
        reads = [json.dumps({"tool": "status", "key": sig}) for sig in gold["status_of"]]
        for rejected in ("I need to check the transactions.", answer):
            with self.subTest(rejected=rejected):
                feedback = []
                replies = iter([rejected, *reads, answer])

                def choose(messages):
                    feedback.append(messages[-1]["content"])
                    return next(replies)

                trial = BENCHMARK["exercise"](case, choose, FIXTURE, repair_replies=True)
                self.assertTrue(BENCHMARK["grade"](trial, gold)["correct"])
                self.assertIn("JSON", feedback[1])
                self.assertEqual(sum(step.get("repair", False) for step in trial["trace"]), 1)

        trial = BENCHMARK["exercise"](case, lambda _: answer, FIXTURE, repair_replies=True)
        self.assertIsNone(trial["answer"])
        self.assertEqual(trial["status"], "missing_evidence")
        self.assertEqual(len(trial["trace"]), 2)

    @unittest.skipUnless(HAS_LEAN, "Lean 4 is unavailable")
    def test_guided_case_checks_the_recipient_credit_proof(self):
        fixture = BENCHMARK["tool_only_fixture"](FIXTURE)
        self.assertEqual(fixture["cases"][:-1], FIXTURE["cases"])
        case = fixture["cases"][-1]
        self.assertIn("Lean", case["task"])
        gold = fixture["expected"][case["id"]]
        reads = [{"tool": tool, "key": key} for tool, key in gold["reads"]]
        answer = {"answer": gold["facts"]}
        for credit, passed in ((2363723130, False), (2349450100, True)):
            with self.subTest(credit=credit):
                proof = {"verify": {"kind": "balance_delta", "signature": case["seed"]["signature"],
                                    "account": "7", "value": credit}}
                replies = iter([*reads, proof, answer])
                trial = BENCHMARK["exercise"](case, lambda _: json.dumps(next(replies)), fixture, verify_agent_claim,
                                              repair_replies=True)
                graded = BENCHMARK["grade"](trial, gold)
                self.assertTrue(graded["checks"]["required_reads"])
                self.assertEqual(graded["checks"]["required_proof"], passed)
                self.assertEqual(graded["correct"], passed)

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
