"""Unit tests for CEX attribution, freeze-target detection, and Solana Trench bundling scanner."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import attribution  # noqa: E402
import graph_engine  # noqa: E402
import trench_scan  # noqa: E402


# Valid 32-byte base58 Solana addresses for deterministic unit testing
MINT_ADDR = "So11111111111111111111111111111111111111112"
DEPLOYER_ADDR = "vines1vzrYbzLMRdu58ou5XTby4qAqVRLmqo36NKPTg"
BUYER_A = "DRpbCBMxVnDK7maPM5tGv6MvB3v1sRMC86PZ8okm21hy"
BUYER_B = "FWznbcNXWQuHTawe9RxvQ2LdCENssh12dsznf4RiouN5"
SHARED_FUNDER = "4fYNw3dojWmQ4dXtSGE9epjRGy9pFSx62YypT7avPYvA"
BINANCE_SOL = "5tzFkiKscXHK5ZXCGbXZxdw7gTjjD1mBwuoFbhUvuAi9"
BINANCE_EVM = "0x28c6c06298d514db089934071355e5743bf21d60"
JITO_TIP = "96gYZGLnJYVFmbjzopPSU6QiEV5fGqZNyN9nmNhvrZU5"
SIG_CREATE = "5" * 87
SIG_BUY_A = "4" * 87
SIG_BUY_B = "3" * 87


class AttributionAndFreezeTargetTests(unittest.TestCase):
    def test_lookup_entity_fast_solana_and_evm(self):
        sol_hit = attribution.lookup_entity_fast(BINANCE_SOL, include_custom=False)
        self.assertIsNotNone(sol_hit)
        self.assertEqual(sol_hit["kind"], "cex")
        self.assertIn("Binance", sol_hit["entity"])

        evm_hit = attribution.lookup_entity_fast(BINANCE_EVM.upper(), include_custom=False)
        self.assertIsNotNone(evm_hit)
        self.assertEqual(evm_hit["kind"], "cex")
        self.assertIn("Binance", evm_hit["entity"])

        pump_hit = attribution.lookup_entity_fast(trench_scan.PUMPFUN_PROGRAM, include_custom=False)
        self.assertIsNotNone(pump_hit)
        self.assertEqual(pump_hit["kind"], "program")

    def test_detect_cex_freeze_targets_direct_and_deposit_sweep(self):
        edges = [
            # Direct deposit into Binance EVM hot wallet
            {
                "source": "0x1111111111111111111111111111111111111111",
                "target": BINANCE_EVM,
                "asset": "WBTC",
                "chain": "ethereum",
                "amount": 6.3,
                "signatures": ["0x" + "a" * 64],
                "timestamp": "2026-12-14T21:15:00Z",
            },
            # 1-hop deposit sweep: attacker -> fresh deposit address -> Binance Solana hot wallet
            {
                "source": DEPLOYER_ADDR,
                "target": BUYER_A,
                "asset": "SOL",
                "chain": "solana",
                "amount": 120.5,
                "signatures": [SIG_BUY_A],
                "timestamp": "2026-12-14T21:20:00Z",
            },
            {
                "source": BUYER_A,
                "target": BINANCE_SOL,
                "asset": "SOL",
                "chain": "solana",
                "amount": 120.4,
                "signatures": [SIG_BUY_B],
                "timestamp": "2026-12-14T21:22:00Z",
            },
        ]
        targets = attribution.detect_cex_freeze_targets(edges)
        patterns = {t["pattern"] for t in targets}
        self.assertIn("direct_to_exchange_hot_wallet", patterns)
        self.assertIn("cex_deposit_address_sweep", patterns)
        sweep = next(t for t in targets if t["pattern"] == "cex_deposit_address_sweep")
        self.assertEqual(sweep["deposit_or_sender_address"], BUYER_A)
        self.assertEqual(sweep["attacker_source"], DEPLOYER_ADDR)
        self.assertEqual(sweep["hot_wallet"], BINANCE_SOL)
        self.assertIn("Binance", sweep["exchange"])


class TrenchScanTests(unittest.TestCase):
    def test_trench_scan_detects_slot0_jito_bundle_shared_funder_and_traps(self):
        curve = trench_scan.derive_pumpfun_bonding_curve(MINT_ADDR) or "11111111111111111111111111111111"

        def fake_rpc(method, params):
            if method == "getAccountInfo":
                addr = params[0]
                if addr == MINT_ADDR:
                    return {
                        "context": {"slot": 400000100},
                        "value": {
                            "owner": trench_scan.TOKEN_2022_PROGRAM,
                            "data": {
                                "parsed": {
                                    "type": "mint",
                                    "info": {
                                        "decimals": 6,
                                        "supply": "1000000000000000",  # 1B tokens (6 dec)
                                        "mintAuthority": DEPLOYER_ADDR,
                                        "freezeAuthority": None,
                                        "extensions": [
                                            {"extension": "permanentDelegate", "state": {"delegate": DEPLOYER_ADDR}},
                                        ],
                                    },
                                }
                            },
                        },
                    }
                if addr == curve:
                    return {"context": {"slot": 400000100}, "value": {"owner": trench_scan.PUMPFUN_PROGRAM, "data": ""}}
                return {"context": {"slot": 400000100}, "value": None}

            if method == "getTokenLargestAccounts":
                return {
                    "value": [
                        {"address": "TokAccA", "amount": "220000000000000"},
                        {"address": "TokAccB", "amount": "180000000000000"},
                    ]
                }

            if method == "getMultipleAccounts":
                return {
                    "value": [
                        {"data": {"parsed": {"info": {"owner": BUYER_A}}}},
                        {"data": {"parsed": {"info": {"owner": BUYER_B}}}},
                    ]
                }

            if method == "getSignaturesForAddress":
                addr = params[0]
                if addr == DEPLOYER_ADDR:
                    return [{"signature": SIG_CREATE, "slot": 400000000}]
                return [
                    {"signature": SIG_BUY_B, "slot": 400000000, "err": None},
                    {"signature": SIG_BUY_A, "slot": 400000000, "err": None},
                    {"signature": SIG_CREATE, "slot": 400000000, "err": None},
                ]

            if method == "getTransaction":
                sig = params[0]
                if sig == SIG_CREATE:
                    return {
                        "slot": 400000000,
                        "blockTime": 1765746720,
                        "transaction": {
                            "message": {
                                "accountKeys": [DEPLOYER_ADDR, curve, JITO_TIP],
                                "instructions": [{"programId": trench_scan.PUMPFUN_PROGRAM}],
                            }
                        },
                        "meta": {
                            "err": None,
                            "preBalances": [5_000_000_000, 0, 0],
                            "postBalances": [3_000_000_000, 1_990_000_000, 10_000_000],
                            "preTokenBalances": [],
                            "postTokenBalances": [
                                {"mint": MINT_ADDR, "owner": DEPLOYER_ADDR, "uiTokenAmount": {"amount": "100000000000000"}}
                            ],
                            "innerInstructions": [],
                        },
                    }
                if sig == SIG_BUY_A:
                    return {
                        "slot": 400000000,
                        "blockTime": 1765746720,
                        "transaction": {
                            "message": {
                                "accountKeys": [BUYER_A, curve, JITO_TIP],
                                "instructions": [{"programId": trench_scan.PUMPFUN_PROGRAM}],
                            }
                        },
                        "meta": {
                            "err": None,
                            "preBalances": [4_000_000_000, 1_990_000_000, 10_000_000],
                            "postBalances": [1_990_000_000, 3_990_000_000, 20_000_000],
                            "preTokenBalances": [],
                            "postTokenBalances": [
                                {"mint": MINT_ADDR, "owner": BUYER_A, "uiTokenAmount": {"amount": "220000000000000"}}
                            ],
                            "innerInstructions": [],
                        },
                    }
                if sig == SIG_BUY_B:
                    return {
                        "slot": 400000000,
                        "blockTime": 1765746720,
                        "transaction": {
                            "message": {
                                "accountKeys": [BUYER_B, curve],
                                "instructions": [{"programId": trench_scan.PUMPFUN_PROGRAM}],
                            }
                        },
                        "meta": {
                            "err": None,
                            "preBalances": [3_000_000_000, 3_990_000_000],
                            "postBalances": [1_500_000_000, 5_490_000_000],
                            "preTokenBalances": [],
                            "postTokenBalances": [
                                {"mint": MINT_ADDR, "owner": BUYER_B, "uiTokenAmount": {"amount": "180000000000000"}}
                            ],
                            "innerInstructions": [],
                        },
                    }
            raise AssertionError(f"Unexpected RPC call: {method} {params}")

        def fake_funding(wallet):
            if wallet == DEPLOYER_ADDR:
                return {"edges": [{"source": BINANCE_SOL, "signature": "f1"}]}
            if wallet in (BUYER_A, BUYER_B):
                return {"edges": [{"source": SHARED_FUNDER, "signature": "f2"}]}
            return {"edges": []}

        res = trench_scan.trench_scan_mint(MINT_ADDR, rpc_fn=fake_rpc, funding_fn=fake_funding)
        self.assertEqual(res["venue"], "Pump.fun")
        self.assertEqual(res["token_program"], "Token-2022")
        self.assertEqual(res["safety"]["mint_authority"], DEPLOYER_ADDR)
        self.assertIn("permanentDelegate", res["safety"]["risky_token2022_extensions"])
        self.assertEqual(res["launch"]["deployer"], DEPLOYER_ADDR)
        self.assertEqual(res["bundling"]["slot_0_buyer_count"], 3)
        self.assertEqual(res["bundling"]["bundled_supply_pct"], 50.0)
        self.assertEqual(res["bundling"]["bundled_tokens_atomic"], "500000000000000")
        self.assertEqual(len(res["bundling"]["shared_funder_rings"]), 1)
        self.assertEqual(res["bundling"]["shared_funder_rings"][0]["funder"], SHARED_FUNDER)
        self.assertTrue(len(res["cex_links"]["deployer_cex_funding"]) >= 1)
        self.assertEqual(res["verdict"]["risk_level"], "CRITICAL")
        self.assertGreaterEqual(res["verdict"]["risk_score"], 75)
        self.assertTrue(len(res["graph"]["nodes"]) >= 4)
        self.assertTrue(len(res["graph"]["edges"]) >= 3)

        # Verify graph_engine absorbs trench_scan observations cleanly
        assembled = graph_engine.assemble_graph_from_observations(
            "Check this CA",
            {"address": MINT_ADDR},
            [{"evidence": "E1", "request": {"tool": "trench_scan", "key": MINT_ADDR}, "result": res}],
        )
        self.assertGreaterEqual(len(assembled["graph"]["nodes"]), 4)
        self.assertEqual(len(assembled["items"]), 1)


if __name__ == "__main__":
    unittest.main()
