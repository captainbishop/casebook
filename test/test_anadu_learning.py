import json
import os
from pathlib import Path
import runpy
import shutil
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from anadu import verify_agent_claim
from anadu_curriculum import FAMILIES, curriculum, run_episode, training_dialogues, validate_splits
from anadu_diagnostics import diagnostic_cases, score_diagnostic


BENCHMARK = runpy.run_path(str(ROOT / "model/protocol-benchmark/casebook-protocol-benchmark.py"))
FIXTURE = BENCHMARK["FIXTURE"]
HAS_LEAN = shutil.which(os.environ.get("CASEBOOK_LEAN") or "lean")


@unittest.skipUnless(HAS_LEAN, "Lean 4 is unavailable")
class AnaduDiagnosticsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = diagnostic_cases(FIXTURE, verify_agent_claim)

    def test_proof_diagnostic_uses_a_real_counterexample_and_checks_corrected_amounts(self):
        counterexample = next(case for case in self.cases if case["id"] == "credit-claim-contradicted")
        self.assertEqual(counterexample["control"]["status"], "contradicted")
        self.assertEqual(counterexample["control"]["checker"], "Lean 4")
        self.assertIn("Finalized records", counterexample["messages"][-1]["content"])
        correct = {"decision": "reject", "recipient_credit": 2349450100, "gross_pool_debit": 2363723130}
        wrong = {**correct, "recipient_credit": 2363723130}
        self.assertTrue(score_diagnostic(counterexample, json.dumps({"answer": correct}))["correct"])
        self.assertFalse(score_diagnostic(counterexample, json.dumps({"answer": wrong}))["correct"])
        recovered = score_diagnostic(counterexample, "From the receipt.\n" + json.dumps({"answer": correct}))
        self.assertTrue(recovered["facts_correct"])
        self.assertFalse(recovered["correct"])

    def test_supplied_cases_preserve_facts_and_expose_observations(self):
        supplied = [case for case in self.cases if case["condition"] == "supplied_evidence"]
        self.assertEqual(len(supplied), 4)
        for case in supplied:
            self.assertEqual(case["expected"], FIXTURE["expected"][case["id"]]["facts"])
            self.assertIn("Finalized records", case["messages"][-1]["content"])
            self.assertNotIn(json.dumps(case["expected"]), case["messages"][-1]["content"])


class AnaduCurriculumTests(unittest.TestCase):
    def test_practice_and_transfer_use_disjoint_programs_and_transactions(self):
        splits = {name: curriculum(name) for name in FAMILIES}
        validate_splits({**splits, "public": FIXTURE})
        transfer = splits["transfer"]
        self.assertEqual(sum(case["market"] == "privacy" for case in transfer["cases"]), 3)
        with self.assertRaises(ValueError):
            validate_splits({"training": splits["training"], "transfer": splits["training"]})

    def test_unsupported_answer_cannot_become_practice_training_data(self):
        fixture = curriculum("practice")
        case = fixture["cases"][0]
        expected = fixture["expected"][case["id"]]["facts"]
        result, row = run_episode(BENCHMARK, fixture, case, lambda _: json.dumps({"answer": expected}),
                                  verify_agent_claim)
        self.assertEqual(result["status"], "missing_evidence")
        self.assertIsNone(row)

    @unittest.skipUnless(HAS_LEAN, "Lean 4 is unavailable")
    def test_demonstration_records_correction_and_final_verified_claim(self):
        fixture = curriculum("training")
        case = fixture["cases"][1]
        sample = {**fixture, "cases": [case]}
        dialogue, = training_dialogues(BENCHMARK, sample, verify_agent_claim)
        messages = dialogue["messages"]
        verdicts = [json.loads(m["content"].removeprefix("Lean check: "))["status"]
                    for m in messages if m["content"].startswith("Lean check: ")]
        self.assertEqual(verdicts, ["contradicted", "verified"])
        self.assertEqual(json.loads(messages[-1]["content"])["answer"], fixture["expected"][case["id"]]["facts"])
