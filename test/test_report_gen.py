"""Unit tests for publication-grade whole-thread forensic report & 280-char social thread generation."""

import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from report_gen import build_investigation_report


class ReportGenTests(unittest.TestCase):
    def test_whole_thread_synthesis_timeline_and_280_char_posts(self):
        messages = [
            {"role": "user", "text": "Trace 0xbf01878d90c2d483f6bf948b4518267f59421c9f0b89b627b6dd7803f3b478e0"},
            {
                "role": "assistant",
                "text": "Decoded 12.7019 WBTC zero-ETH drain across 2 splits and filtered 1 Unicode spoof.",
                "observations": [
                    {
                        "evidence": "E1",
                        "request": {"tool": "multichain", "chain": "ethereum", "key": "0xbf01878d90c2d483f6bf948b4518267f59421c9f0b89b627b6dd7803f3b478e0"},
                        "result": {
                            "chain": "ethereum",
                            "kind": "tx",
                            "block": 26617463,
                            "timestamp": "2026-12-10T14:22:00Z",
                            "status": "ok",
                            "from": "0x1111111111111111111111111111111111111111",
                            "to": "0x2222222222222222222222222222222222222222",
                            "usd_estimate_total": 609000,
                            "token_transfers": [
                                {
                                    "from": "0x1111111111111111111111111111111111111111",
                                    "to": "0x8a4e00000000000000000000000000000000c1f1",
                                    "amount_ui": "6.3",
                                    "symbol": "WBTC",
                                },
                                {
                                    "from": "0x1111111111111111111111111111111111111111",
                                    "to": "0x3c91000000000000000000000000000000007a9b",
                                    "amount_ui": "6.4017",
                                    "symbol": "WBTC",
                                },
                            ],
                            "poisoning_alerts": [
                                {"spoof_address": "0x8a4efake0000000000000000000000000000c1f1", "mimics": "0x8a4e00000000000000000000000000000000c1f1"}
                            ],
                        },
                    }
                ],
                "proofs": [{"kind": "signed_sum", "status": "verified", "theorem": "Casebook.signedSumVerifiedIff"}],
            },
            {"role": "user", "text": "Check identity for vitalik.eth"},
            {
                "role": "assistant",
                "text": "Resolved vitalik.eth on-chain and checked off-chain Discord timestamp.",
                "observations": [
                    {
                        "evidence": "E2",
                        "request": {"tool": "identity", "key": "vitalik.eth"},
                        "result": {"domain": "vitalik.eth", "ethereum_address": "0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045"},
                    },
                    {
                        "evidence": "E3",
                        "request": {"tool": "identity", "key": "123456789012345678"},
                        "result": {"provider": "discord_id", "snowflake": "123456789012345678", "created_at_utc": "2020-01-01T00:00:00Z"},
                    },
                ],
            },
        ]

        rep = build_investigation_report(
            "",
            "",
            [],
            messages=messages,
            assembled_case={"graph": {"nodes": [{"id": "n1"}, {"id": "n2"}], "edges": [{"source": "n1", "target": "n2"}]}},
            model="anadu-round8",
        )
        self.assertEqual(rep["receipt_count"], 3)
        self.assertEqual(rep["proof_count"], 1)
        self.assertEqual(rep["metrics"]["total_usd"], 609000.0)
        self.assertEqual(rep["metrics"]["spoof_count"], 1)
        self.assertEqual(len(rep["timeline"]), 2)
        self.assertIn("Chronological Fund-Flow Table", rep["markdown"])
        self.assertIn("Verified On-Chain Attribution:", rep["thread_text"])
        self.assertIn("Off-Chain Leads (Unverified Control):", rep["thread_text"])
        self.assertIn("Filtered Spoof / Address-Poisoning Decoys:", rep["thread_text"])

        # Every social thread post must be strictly <= 280 chars and numbered i/N
        self.assertGreaterEqual(len(rep["social_posts"]), 3)
        total = len(rep["social_posts"])
        for idx, post in enumerate(rep["social_posts"], start=1):
            self.assertLessEqual(len(post), 280, f"Post {idx} exceeded 280 chars: {len(post)}")
            self.assertTrue(post.startswith(f"{idx}/{total} "), post)


if __name__ == "__main__":
    unittest.main()
