import os
from pathlib import Path
import shutil
import sys
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from verification import check_funding_timing, inspect_receipt


DEPOSIT = "5rX1zsoVmv7CD3mFYPcpfx6YGhGHNCFdk5HHx2K6ohkAKrwGQkyywH4SCPJDFFAfB2FVFJp4Sukkbv4eQJ2PE5Mh"
WITHDRAWAL = "2uEBbnAoU7Dr3ZRA26hZas8FUrrTCoUa5DxBNWMAuCuoPYkqt8kH1AQ9BmFTXKE9ap9GDV83mqfT3RTuAhk3UWrU"


class VerificationTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which(os.environ.get("CASEBOOK_LEAN") or "lean"), "Lean 4 is unavailable")
    def test_funding_order_only_rules_out_the_reversed_link(self):
        receipts = {
            DEPOSIT: {"signature": DEPOSIT, "success": True, "slot": 479872666},
            WITHDRAWAL: {"signature": WITHDRAWAL, "success": True, "slot": 479865923},
        }
        for event in receipts.values():
            event["source"] = "https://explorer.solana.com/tx/" + event["signature"]
        with patch("verification.receipt", receipts.__getitem__):
            reversed_pair = check_funding_timing(DEPOSIT, WITHDRAWAL)
            self.assertEqual(reversed_pair["status"], "contradicted")
            self.assertEqual(reversed_pair["checker"], "Lean 4")
            self.assertEqual([row["signature"] for row in reversed_pair["receipts"]], [DEPOSIT, WITHDRAWAL])
            self.assertEqual(check_funding_timing(WITHDRAWAL, DEPOSIT)["status"], "unresolved")
            receipts[WITHDRAWAL]["slot"] = receipts[DEPOSIT]["slot"]
            self.assertEqual(check_funding_timing(DEPOSIT, WITHDRAWAL)["status"], "unresolved")

    def test_receipt_remains_available_if_lean_is_missing(self):
        receipt = {"signature": DEPOSIT, "balance_totals": {"opening": "9007199254741000", "closing": "9007199254740995", "fee": "5", "accounts": 2}}
        with patch.dict(os.environ, {"CASEBOOK_LEAN": str(ROOT / "missing-lean.exe")}), patch("verification.receipt", return_value=receipt):
            result = inspect_receipt(DEPOSIT)
        self.assertEqual(result["signature"], DEPOSIT)
        self.assertEqual(result["balance_check"]["status"], "unavailable")
        self.assertNotIn("checker", result["balance_check"])

    @unittest.skipUnless(shutil.which(os.environ.get("CASEBOOK_LEAN") or "lean"), "Lean 4 is unavailable")
    def test_receipt_checks_lamports_exactly_from_rpc_balances(self):
        account = {"pubkey": "11111111111111111111111111111111", "signer": True}
        transaction = {
            "slot": 42,
            "transaction": {"message": {"accountKeys": [account], "instructions": []}},
            "meta": {"err": None, "preBalances": [9007199254741000], "postBalances": [9007199254740995], "fee": 5},
        }
        with patch("evidence.rpc", return_value=transaction):
            result = inspect_receipt(DEPOSIT)
            self.assertEqual(result["balance_check"]["status"], "reconciled")
            self.assertEqual(result["balance_totals"]["closing"], "9007199254740995")
            transaction["meta"]["postBalances"] = [9007199254740994]
            self.assertEqual(inspect_receipt(DEPOSIT)["balance_check"]["status"], "different")
            transaction["meta"]["postBalances"] = []
            self.assertEqual(inspect_receipt(DEPOSIT)["balance_check"]["status"], "unavailable")

    @unittest.skipUnless(shutil.which(os.environ.get("CASEBOOK_LEAN") or "lean"), "Lean 4 is unavailable")
    def test_compiled_lean_checker_caches_and_reuses_native_binary(self):
        from tempfile import TemporaryDirectory
        import verification

        with TemporaryDirectory() as cache_dir, patch.dict(os.environ, {"CASEBOOK_LEAN_CACHE": cache_dir}):
            first = verification.check_with_lean("balance", 100, 95, 5)
            self.assertEqual(first["status"], "reconciled")
            self.assertEqual(first["checker"], "Lean 4")
            binaries = [p for p in Path(cache_dir).iterdir() if p.is_file() and p.name.startswith("casebook-")]
            self.assertEqual(len(binaries), 1)
            second = verification.check_with_lean("funding", 50, 40)
            self.assertEqual(second["status"], "contradicted")
            self.assertEqual(len([p for p in Path(cache_dir).iterdir() if p.is_file() and p.name.startswith("casebook-")]), 1)
