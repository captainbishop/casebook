import json
import os
from pathlib import Path
import shutil
import sys
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from anadu_chat import extract_seed, investigate


SAMPLE_SIG = "5rDXC5sZ974hJ7cjg8LCLbKUk8GCc6u2HQi1NamUZijLdFKxLWZk7DYgcnH1PUT21ffJsfgBCYKHnZKaDLUHf4qr"
SAMPLE_SIG_2 = "5koiuFqbzWExz54bdeQyKhfTxLGsRwjG9m7vCYTiNLxZvkKjmCvGhnWYKn8w59DDHdB9dBa3NZFpNfQX77WdWTky"
SAMPLE_PDA = "HJPjoWUrhoZzkNfRpHuieeFk9WcZWjwy6PBjZ81ngndJ"
SAMPLE_PROG = "whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc"


class AnaduChatTests(unittest.TestCase):
    def test_extract_seed_identifies_signatures_and_addresses(self):
        seed = extract_seed(f"Compare {SAMPLE_SIG} and {SAMPLE_SIG_2} for {SAMPLE_PDA}")
        self.assertEqual(seed["signature"], SAMPLE_SIG)
        self.assertEqual(seed["target_signature"], SAMPLE_SIG_2)
        self.assertEqual(seed["address"], SAMPLE_PDA)

    def test_deterministic_investigator_decodes_pda_and_owner_program(self):
        def fake_reader(req, profiles, traces):
            if req["tool"] == "account":
                return {
                    "address": SAMPLE_PDA, "slot": 480500000, "exists": True, "owner": SAMPLE_PROG,
                    "executable": False, "lamports": "5435760", "data_length": 653,
                    "decoded_account": {"account": "Whirlpool", "status": "decoded", "trailing_bytes": 0,
                                        "fields": {"fee_rate": 3000}},
                }
            if req["tool"] == "attribution":
                return {"address": SAMPLE_PDA, "status": "unattributed"}
            if req["tool"] == "program":
                return {"program": SAMPLE_PROG, "deployment": {"slot": 457152296, "upgrade_authority": None},
                        "interface": {"status": "published"}, "instructions": {"total": 66}}
            raise AssertionError(req)

        with patch.dict(os.environ, {"ANADU_API_URL": ""}):
            res = investigate(f"Explain pool {SAMPLE_PDA}", reader=fake_reader)
        self.assertEqual(res["status"], "answered")
        self.assertIn("Whirlpool", res["answer"])
        self.assertIn("fee_rate=3000", res["answer"])
        self.assertEqual(res["evidence"], ["E1", "E2", "E3"])

    @unittest.skipUnless(shutil.which(os.environ.get("CASEBOOK_LEAN") or "lean"), "Lean 4 is unavailable")
    def test_deterministic_investigator_runs_lean_funding_order_on_two_signatures(self):
        def fake_reader(req, profiles, traces):
            sig = req["key"]
            slot = 480000500 if sig == SAMPLE_SIG else 480000100
            tr = {"signature": sig, "slot": slot, "success": True, "instructions": {"items": [], "next_offset": None},
                  "program_interfaces": {}, "balance_check": {"status": "reconciled"}, "balances": {"tokens": {"items": []}}}
            traces[sig] = {"slot": slot, "success": True}
            return tr

        with patch.dict(os.environ, {"ANADU_API_URL": ""}):
            res = investigate(f"Did {SAMPLE_SIG} fund {SAMPLE_SIG_2}?", reader=fake_reader)
        self.assertEqual(res["proofs"][0]["status"], "contradicted")
        self.assertEqual(res["proofs"][0]["checker"], "Lean 4")
        self.assertIn("contradicted", res["answer"])

    @unittest.skipUnless(shutil.which(os.environ.get("CASEBOOK_LEAN") or "lean"), "Lean 4 is unavailable")
    def test_deterministic_investigator_verifies_token_transfer_fee_difference_with_lean(self):
        def fake_reader(req, profiles, traces):
            return {
                "signature": SAMPLE_SIG, "slot": 480352444, "success": True,
                "instructions": {"items": [], "next_offset": None},
                "program_interfaces": {}, "balance_check": {"status": "reconciled"},
                "balances": {"tokens": {"items": [
                    {"mint": SAMPLE_PDA, "delta_atomic": "-26925492"},
                    {"mint": SAMPLE_PDA, "delta_atomic": "26117727"},
                ]}},
            }

        with patch.dict(os.environ, {"ANADU_API_URL": ""}):
            res = investigate(f"Check fee delta on {SAMPLE_SIG}", reader=fake_reader)
        self.assertEqual(res["proofs"][0]["status"], "verified")
        self.assertEqual(res["proofs"][0]["value"], 807765)
        self.assertIn("807765", res["answer"])

    def test_deterministic_investigator_handles_instructions_without_action_key(self):
        def fake_reader(req, profiles, traces):
            if req["tool"] == "trace":
                return {
                    "signature": SAMPLE_SIG, "slot": 480352444, "success": True,
                    "instructions": {
                        "items": [
                            {"path": "0", "rpc_type": "transfer", "program": "11111111111111111111111111111111"},
                            {"path": "1.0", "action": "swap", "program": SAMPLE_PROG},
                        ],
                        "next_offset": None,
                    },
                    "program_interfaces": {}, "balance_check": {"status": "reconciled"},
                    "balances": {"tokens": {"items": []}},
                }
            raise AssertionError(req)

        with patch.dict(os.environ, {"ANADU_API_URL": ""}):
            res = investigate(f"Decode {SAMPLE_SIG}", reader=fake_reader)
        self.assertEqual(res["status"], "answered")
        self.assertIn("#0 transfer", res["answer"])
        self.assertIn("#1.0 swap", res["answer"])


if __name__ == "__main__":
    unittest.main()
