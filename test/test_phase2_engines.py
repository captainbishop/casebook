"""Unit tests for Phase 2 native investigator engines: clustering, exploit_scorecard (Lean 4), and multi-chain monitors."""

from pathlib import Path
import shutil
import sys
import os
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from clustering import analyze_cluster
from exploit_scorecard import score_exploit
from monitor import delete_monitor, list_alerts, list_monitors, poll_monitors, upsert_monitor


class Phase2EnginesTests(unittest.TestCase):
    def test_clustering_separates_cryptographic_proof_from_public_infrastructure(self):
        attacker = "7FLVBYpdyw8oXjzRSjAGKwfzumE5GjY6y9WM5xqMFoXE"
        exploit_prog = "3vbBHRPS4mib1Y7DWCV5Y1mDxzSe47Vr7Cqu3snhU7Gc"
        funder = "F7p3dFrjRTbtRp8FRF6qHLomXbKRBzpvBLjtQcfcgmNe"
        unrelated = "GzyhwK4y7EKPEevAMc2TEpgi1Y3znwj14FUzkHmCMiNP"
        relay_vault = "7uTT8Xi5RWXzy7h9XL244GRgEycDYDhLjr3ZyNdXi8pZ"

        def fake_hist(addr):
            if addr == attacker:
                return {"events": [
                    {"signature": "s1", "slot": 500, "transfers": [
                        {"asset": "SOL", "source": attacker, "destination": relay_vault, "atomic": "1000000000"},
                    ]},
                ]}
            if addr == unrelated:
                return {"events": [
                    {"signature": "s2", "slot": 505, "transfers": [
                        {"asset": "SOL", "source": unrelated, "destination": relay_vault, "atomic": "2000000000"},
                    ]},
                ]}
            return {"events": []}

        def fake_prog(addr):
            if addr == exploit_prog:
                return {"deployment": {"upgrade_authority": attacker, "slot": 480297498}}
            raise ValueError("not a program")

        def fake_fund(addr):
            if addr == attacker:
                return {"edges": [{"source": funder, "destination": attacker}]}
            return {"edges": []}

        res = analyze_cluster(
            [attacker, exploit_prog, funder, unrelated],
            history_fn=fake_hist, program_fn=fake_prog, funding_fn=fake_fund, trace_fn=lambda s: {},
        )
        # attacker + exploit_prog (cryptographic_proof) + funder (direct_sol_funder) cluster together;
        # unrelated only shared public Relay vault so MUST stay in a separate cluster!
        clusters = {frozenset(c["members"]): c for c in res["clusters"]}
        self.assertIn(frozenset([attacker, exploit_prog, funder]), clusters)
        self.assertIn(frozenset([unrelated]), clusters)
        self.assertEqual(clusters[frozenset([attacker, exploit_prog, funder])]["highest_evidence_tier"], "cryptographic_proof")
        pub_links = [l for l in res["links"] if l["signal"] == "shared_public_infrastructure"]
        self.assertEqual(len(pub_links), 1)
        self.assertFalse(pub_links[0]["cluster_eligible"])

    def test_exploit_scorecard_separates_burn_net_gain_jito_and_verifies_with_lean(self):
        sig1 = "2WqFMpXzFYpkFyEaimmNz9ZCEhwP5swWQWt63Zs3ftkbvud6BM8XQehZ3a6yVjTrXCD3Vhi4ipgR39QcQQmjtXsk"
        attacker = "7FLVBYpdyw8oXjzRSjAGKwfzumE5GjY6y9WM5xqMFoXE"
        victim_pool = "5YrRAQag9BbJkauDtJkd1vsTquXT6N46oU8rJ66GDxHd"
        usdc_pool = "FVVUPkXtkiwYz8epMSGMgNwZNVKcyyWfN9iQSJ9z5SX4"
        jito = "DfXygSm4jCyNCybVYYK6DwvWqjKee8pbDmJGcLWNDXjh"

        def fake_trace(sig):
            return {
                "signature": sig, "slot": 480366615, "success": True, "fee_lamports": 10000,
                "accounts": [{"address": attacker}],
                "invoked_programs": ["KLend2g3cP87fffoy8q1mQqGKjrxjC8boSyAYavgmjD", "HYEXCHtHkBagdStcJCp3xbbb9B7sdMdWXFNj6mdsG4hn"],
                "balance_check": {"status": "reconciled"},
                "balance_changes": {
                    "native": [
                        {"address": attacker, "delta_lamports": "-5000010000"},
                        {"address": jito, "delta_lamports": "5000000000"},
                    ],
                    "tokens": [
                        # 900,000 hyUSD burned from victim Earn Pool (net supply delta = -900_000_000_000)
                        {"mint": "5YMkXAYccHSGnHn9nob9xEvv6Pvka9DZWH7nTbotTu9E", "owner_after": victim_pool,
                         "decimals_after": 6, "delta_atomic": "-900000000000"},
                        # 500,000 USDC moved cleanly from pool to attacker (net supply delta = 0)
                        {"mint": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", "owner_after": usdc_pool,
                         "decimals_after": 6, "delta_atomic": "-500000000000"},
                        {"mint": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", "owner_after": attacker,
                         "decimals_after": 6, "delta_atomic": "500000000000"},
                    ],
                },
            }

        res = score_exploit([sig1], trace_fn=fake_trace)
        self.assertEqual(res["totals"]["jito_mev_tips_sol"], "5")
        self.assertIn("Kamino Lending", res["flash_loan_protocols_detected"])
        by_sym = {m["symbol"]: m for m in res["mint_supply_breakdowns"]}
        self.assertEqual(by_sym["hyUSD"]["supply_event"], "net_burn")
        self.assertEqual(by_sym["hyUSD"]["net_supply_delta_ui"], "-900000")
        self.assertEqual(by_sym["USDC"]["supply_event"], "conserved_transfer")
        self.assertEqual(by_sym["USDC"]["net_supply_delta_ui"], "0")
        if shutil.which(os.environ.get("CASEBOOK_LEAN") or "lean"):
            self.assertTrue(all(p["status"] == "verified" for p in res["lean_proofs"]))
            self.assertGreaterEqual(len(res["lean_proofs"]), 4)

    def test_multichain_monitor_detects_evm_breakout_and_solana_program_upgrade(self):
        eth_wallet = "0x076E8513e62C7779f0D6a97B59e6AE10d418b4A3"
        sol_prog = "HYEXCHtHkBagdStcJCp3xbbb9B7sdMdWXFNj6mdsG4hn"
        webhooks_sent = []

        with TemporaryDirectory() as tmp:
            store = Path(tmp) / "cases.sqlite3"
            m_eth = upsert_monitor(eth_wallet, chain="ethereum", label="Hylo Principal", min_delta=10.0,
                                   webhook_url="https://hooks.example.org/test", store=store)
            m_prog = upsert_monitor(sol_prog, chain="solana", kind="program", label="Hylo Exchange", store=store)
            self.assertEqual(len(list_monitors(store=store)["monitors"]), 2)

            # First poll sets baseline (4,169 ETH, nonce 5; program slot 465473117)
            state = {"eth_wei": 4169 * 10**18, "nonce": 5, "dep_slot": 465473117, "auth": "GzyhwK4y7EKPEevAMc2TEpgi1Y3znwj14FUzkHmCMiNP"}

            def fake_evm_rpc(chain, method, params):
                return hex(state["eth_wei"]) if method == "eth_getBalance" else hex(state["nonce"])

            def fake_prog(addr):
                return {"deployment": {"slot": state["dep_slot"], "upgrade_authority": state["auth"]}}

            p1 = poll_monitors(store=store, evm_rpc_fn=fake_evm_rpc, program_fn=fake_prog,
                               webhook_fn=lambda u, p: webhooks_sent.append((u, p)))
            self.assertEqual(p1["new_alerts_count"], 0)

            # Second poll: 1,428 ETH breakout + nonce jump + Solana program upgrade!
            state["eth_wei"] = 2741 * 10**18
            state["nonce"] = 7
            state["dep_slot"] = 481000000
            p2 = poll_monitors(store=store, evm_rpc_fn=fake_evm_rpc, program_fn=fake_prog,
                               webhook_fn=lambda u, p: webhooks_sent.append((u, p)))
            alert_types = {a["alert_type"] for a in p2["new_alerts"]}
            self.assertIn("evm_balance_breakout", alert_types)
            self.assertIn("evm_nonce_jump", alert_types)
            self.assertIn("program_upgrade", alert_types)
            self.assertGreaterEqual(len(webhooks_sent), 2)
            self.assertEqual(len(list_alerts(store=store)["alerts"]), 3)

            delete_monitor(m_eth["id"], store=store)
            self.assertEqual(len(list_monitors(store=store)["monitors"]), 1)


if __name__ == "__main__":
    unittest.main()
