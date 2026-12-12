import json
from pathlib import Path
import runpy
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
BENCHMARK = runpy.run_path(str(ROOT / "model/protocol-benchmark/casebook-protocol-benchmark.py"))
FIXTURE = BENCHMARK["FIXTURE"]


def play(case_id, *actions, **options):
    case = next(case for case in FIXTURE["cases"] if case["id"] == case_id)
    replies = iter(actions)
    messages = []

    def choose(context):
        messages[:] = context
        return json.dumps(next(replies))

    result = BENCHMARK["exercise"](case, choose, FIXTURE, **options)
    return BENCHMARK["grade"](result, FIXTURE["expected"][case_id]), messages


def read(tool, key):
    return {"tool": tool, "key": key}


class GroundedProtocolEvidenceTests(unittest.TestCase):
    def test_mistyped_keys_and_redundant_status_do_not_spend_the_last_read(self):
        case = next(case for case in FIXTURE["cases"] if case["id"] == "privacy-two-proposed-exits")
        seed = case["seed"]
        result, _ = play(
            case["id"], read("protocol", seed["program"]), read("history", seed["entry"]),
            read("status", seed["entry"]), read("receipt", seed["entry"]),
            read("status", seed["entry"]), read("status", seed["candidate_a"]),
            read("status", seed["candidate_b"]), {"answer": {}}, grounded=True,
        )
        self.assertEqual(result["status"], "answered")
        self.assertTrue(result["checks"]["required_reads"])
        self.assertEqual(result["read_count"], 5)
        self.assertEqual([step["tool"] for step in result["trace"] if step.get("cached")], ["status"])
        self.assertIn("32-byte address", result["trace"][1]["error"])

    def test_stake_pool_roles_are_bound_to_the_outer_instruction_and_its_source(self):
        program, reference = next(iter(FIXTURE["references"].items()))
        for case_id, slot, operation, reserve_index in (
            ("stake-pool-entry", 479872666, "DepositSol", 2),
            ("stake-pool-exit", 479865923, "WithdrawSol", 4),
        ):
            with self.subTest(case_id=case_id):
                signature = next(sig for sig, row in FIXTURE["receipts"].items() if row["slot"] == slot)
                _, messages = play(case_id, read("receipt", signature), {"answer": {}}, grounded=True)
                payload = json.loads(messages[-1]["content"].removeprefix("Result from receipt: "))
                action, = payload["decoded_instructions"]
                self.assertEqual(action["operation"], operation)
                self.assertEqual(action["path"], "3")
                self.assertEqual(action["program"], program)
                self.assertEqual(action["source"], reference["source"])
                self.assertTrue(payload["citation"].endswith(signature))
                self.assertEqual(action["accounts"]["reserve"]["index"], reserve_index)
                self.assertEqual(action["accounts"]["share_mint"]["address"], "pSo1f9nQXWgXibFtKf7NWYxb5enAM4qfP6UJSiXRQfL")

    def test_legacy_mode_keeps_original_receipt_shape(self):
        case = next(case for case in FIXTURE["cases"] if case["id"] == "stake-pool-exit")
        signature = case["seed"]["signature"]
        _, messages = play(case["id"], read("receipt", signature), {"answer": {}})
        payload = json.loads(messages[-1]["content"].removeprefix("Result from receipt: "))
        self.assertEqual(payload, FIXTURE["receipts"][signature])

    def test_long_receipt_uses_remaining_reply_space(self):
        self.assertEqual(BENCHMARK["generation_budget"](2775, 3072, 384), 297)
        self.assertEqual(BENCHMARK["generation_budget"](2262, 3072, 384), 384)
        with self.assertRaises(BENCHMARK["ContextLimit"]):
            BENCHMARK["generation_budget"](3072, 3072, 384)

    def test_wrong_instruction_claim_gets_a_source_backed_retry(self):
        case_id = "stake-pool-entry"
        facts = FIXTURE["expected"][case_id]["facts"]
        seed = next(case["seed"] for case in FIXTURE["cases"] if case["id"] == case_id)
        result, _ = play(
            case_id, read("history", seed["wallet"]), read("receipt", facts["signature"]),
            {"answer": {**facts, "action_path": "3.1"}}, read("protocol", seed["program"]),
            {"answer": facts}, grounded=True,
        )
        feedback, = [step["evidence_check"] for step in result["trace"] if "evidence_check" in step]
        self.assertIn("Read the protocol reference", feedback)
        self.assertIn("3.1", feedback)
        self.assertTrue(result["correct"])

    def test_repeated_claim_with_wrong_role_is_blocked(self):
        case_id = "stake-pool-exit"
        facts = FIXTURE["expected"][case_id]["facts"]
        seed = next(case["seed"] for case in FIXTURE["cases"] if case["id"] == case_id)
        wrong = {"answer": {**facts, "reserve": facts["share_mint"]}}
        result, _ = play(
            case_id, read("protocol", seed["program"]), read("receipt", seed["signature"]),
            wrong, wrong, grounded=True,
        )
        self.assertEqual(result["status"], "evidence_mismatch")
        self.assertEqual(len([step for step in result["trace"] if "evidence_check" in step]), 2)
        self.assertFalse(result["correct"])


if __name__ == "__main__":
    unittest.main()
