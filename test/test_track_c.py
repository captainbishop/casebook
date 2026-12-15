"""Unit tests for Track C: Law-Enforcement Freeze Dossier, Proof Bundle integration, and Solana Inscription."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import inscribe_agent  # noqa: E402
import proof_bundle  # noqa: E402
import report_gen  # noqa: E402


BINANCE_SOL = "5tzFkiKscXHK5ZXCGbXZxdw7gTjjD1mBwuoFbhUvuAi9"
BINANCE_EVM = "0x28c6c06298d514db089934071355e5743bf21d60"
ATTACKER_SOL = "vines1vzrYbzLMRdu58ou5XTby4qAqVRLmqo36NKPTg"
DEPOSIT_SOL = "DRpbCBMxVnDK7maPM5tGv6MvB3v1sRMC86PZ8okm21hy"


class LawEnforcementDossierTests(unittest.TestCase):
    def test_report_extracts_cex_freeze_targets_and_builds_le_brief(self):
        observations = [
            {
                "evidence": "E1",
                "request": {"tool": "multichain", "key": "0x" + "a" * 64, "chain": "ethereum"},
                "result": {
                    "kind": "tx",
                    "chain": "ethereum",
                    "block": 26617463,
                    "timestamp": "2026-12-14T21:15:00Z",
                    "from": "0x1111111111111111111111111111111111111111",
                    "to": BINANCE_EVM,
                    "token_transfers": [
                        {
                            "from": "0x1111111111111111111111111111111111111111",
                            "to": BINANCE_EVM,
                            "symbol": "WBTC",
                            "amount_ui": "6.30",
                        }
                    ],
                    "usd_estimate_total": 302000,
                },
            },
            {
                "evidence": "E2",
                "request": {"tool": "auto_trace", "key": ATTACKER_SOL, "chain": "solana"},
                "result": {
                    "seed": ATTACKER_SOL,
                    "edges": [
                        {
                            "source": ATTACKER_SOL,
                            "target": DEPOSIT_SOL,
                            "asset": "SOL",
                            "chain": "solana",
                            "amount": 500.0,
                            "signatures": ["4" * 87],
                        },
                        {
                            "source": DEPOSIT_SOL,
                            "target": BINANCE_SOL,
                            "asset": "SOL",
                            "chain": "solana",
                            "amount": 499.9,
                            "signatures": ["3" * 87],
                        },
                    ],
                },
            },
        ]
        proofs = [
            {
                "kind": "signed_sum",
                "terms": [630000000, 640170000],
                "value": 1270170000,
                "status": "verified",
                "theorem": "Casebook.signedSumVerifiedIff",
            }
        ]
        rep = report_gen.build_investigation_report(
            "Trace exploit cashout to CEX",
            "Confirmed WBTC and SOL cashouts into Binance hot wallets.",
            observations,
            proofs=proofs,
        )
        self.assertGreaterEqual(len(rep["cex_freeze_targets"]), 2)
        self.assertGreaterEqual(rep["metrics"]["freeze_target_count"], 2)
        le = rep["law_enforcement_brief"]
        self.assertIn("Law-Enforcement & Exchange Freeze Dossier", le)
        self.assertIn("Binance", le)
        self.assertIn("Casebook.signedSumVerifiedIff", le)
        self.assertIn("Epistemic Boundary", le)

        # Ensure proof_bundle preserves LE brief & freeze targets end-to-end
        prep = proof_bundle.prepare_bundle({
            "title": "LE Freeze Test Case",
            "question": "Trace exploit cashout",
            "answer": "Confirmed cashout.",
            "observations": observations,
            "proofs": proofs,
            "report": rep,
        })
        bundle = prep["bundle"]
        self.assertIn("law_enforcement_brief", bundle["payload"]["report"])
        self.assertEqual(len(bundle["payload"]["report"]["cex_freeze_targets"]), len(rep["cex_freeze_targets"]))
        verif = proof_bundle.verify_bundle(bundle, run_lean=False)
        self.assertEqual(verif["verdict"], "verified_unsigned")


class SolanaInscriptionTests(unittest.TestCase):
    def test_manifest_memo_roundtrip_and_onchain_verify(self):
        manifest = inscribe_agent.build_inscription_manifest(adapter_sha256="deadbeef" * 8, adapter_size_mb=180.0)
        self.assertEqual(manifest["memo_program"], inscribe_agent.MEMO_V2_PROGRAM)
        self.assertTrue(manifest["solana_memo_raw"]["roundtrip_verified"])
        self.assertIn("arweave_irys", manifest)

        lean_memo = manifest["solana_memo_raw"]["lean_kernel"]
        brain_memo = manifest["solana_memo_raw"]["brain_spec"]
        self.assertGreaterEqual(lean_memo["chunk_count"], 1)
        self.assertGreaterEqual(brain_memo["chunk_count"], 1)

        # Every single Solana Memo v2 frame must be <= 500 UTF-8 bytes
        for chunk in lean_memo["chunks"] + brain_memo["chunks"]:
            self.assertLessEqual(len(chunk["memo_utf8"].encode("utf-8")), inscribe_agent.MAX_MEMO_BYTES)

        # Reassemble Lean kernel and confirm byte-identical SHA-256
        reassembled = inscribe_agent.verify_and_reassemble_memo_chunks(
            lean_memo["chunks"],
            expected_sha256=manifest["artifacts"]["lean_kernel"]["sha256"],
        )
        self.assertTrue(reassembled["verified"])
        self.assertIn("theorem signedSumVerifiedIff", reassembled["content_utf8"])

        # Verify on-chain SPL Memo v2 reassembly against mocked finalized Solana mainnet receipts
        sig_to_memo = {}
        sigs = []
        b58_digits = "123456789ABCDEFGHJKLMNPQRSTUVWXYZ"
        for idx, ch in enumerate(lean_memo["chunks"]):
            sig = "2" * 86 + b58_digits[idx % len(b58_digits)] + "1"
            sigs.append(sig)
            sig_to_memo[sig] = ch["memo_utf8"]

        def fake_rpc(method, params):
            self.assertEqual(method, "getTransaction")
            sig = params[0]
            return {
                "slot": 481896016,
                "blockTime": 1797356945,
                "meta": {"err": None},
                "transaction": {
                    "message": {
                        "accountKeys": [{"pubkey": "11111111111111111111111111111111", "signer": True}],
                        "instructions": [
                            {
                                "program": "spl-memo",
                                "programId": inscribe_agent.MEMO_V2_PROGRAM,
                                "parsed": sig_to_memo[sig],
                            }
                        ],
                    }
                },
            }

        onchain = inscribe_agent.verify_onchain_inscription(",".join(sigs), rpc_fn=fake_rpc)
        self.assertTrue(onchain["verified"])
        self.assertEqual(onchain["transactions_checked"], len(sigs))
        self.assertTrue(onchain["reassembled_artifacts"]["lean4"]["matches_local_artifact"])

        # Tampering or dropping a chunk must fail cleanly
        if len(lean_memo["chunks"]) > 1:
            with self.assertRaises(ValueError):
                inscribe_agent.verify_and_reassemble_memo_chunks(lean_memo["chunks"][:-1])
        tampered = list(lean_memo["chunks"])
        bad = dict(tampered[0])
        bad["memo_utf8"] = bad["memo_utf8"][:-2] + ("AA" if not bad["memo_utf8"].endswith("AA") else "BB")
        tampered[0] = bad
        with self.assertRaises(Exception):
            inscribe_agent.verify_and_reassemble_memo_chunks(
                tampered, expected_sha256=manifest["artifacts"]["lean_kernel"]["sha256"]
            )

    def test_coingecko_token_intel_and_risk_flags(self):
        import portfolio

        mint = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"

        def fake_market(url, headers=None):
            self.assertIn(mint, url)
            return {
                "data": {
                    "attributes": {
                        "name": "Bonk",
                        "symbol": "BONK",
                        "price_usd": "0.0000185",
                        "fdv_usd": "1850000000",
                        "market_cap_usd": "1400000000",
                        "total_reserve_in_usd": "12000",
                        "volume_usd": {"h24": "95000000"},
                        "coingecko_coin_id": "bonk",
                    }
                },
                "included": [
                    {
                        "type": "pool",
                        "attributes": {
                            "name": "BONK / SOL",
                            "address": "pool1",
                            "reserve_in_usd": "12000",
                            "volume_usd": {"h24": "50000000"},
                            "price_change_percentage": {"h24": "-3.2"},
                        },
                        "relationships": {"dex": {"data": {"id": "raydium"}}},
                    }
                ],
            }

        res = portfolio.coingecko_token_intel(mint, market_fn=fake_market)
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["symbol"], "BONK")
        self.assertEqual(res["attribution"]["provider"], "CoinGecko API")
        self.assertEqual(len(res["top_pools"]), 1)
        self.assertGreaterEqual(len(res["market_risk_flags"]), 1)

    def test_build_unsigned_and_validate_broadcast_memo_tx(self):
        import base64
        from solders.hash import Hash
        from solders.instruction import AccountMeta, Instruction
        from solders.message import Message
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction

        def fake_rpc(method, params):
            if method == "getLatestBlockhash":
                return {"value": {"blockhash": str(Hash.default()), "lastValidBlockHeight": 999999}}
            if method == "sendTransaction":
                return "5" * 87
            raise AssertionError(f"Unexpected RPC {method}")

        built = inscribe_agent.build_unsigned_memo_tx(ATTACKER_SOL, "CB2|anadu|test", rpc_fn=fake_rpc)
        self.assertEqual(built["payer"], ATTACKER_SOL)
        self.assertEqual(built["memo_program"], inscribe_agent.MEMO_V2_PROGRAM)
        raw = base64.b64decode(built["unsigned_tx_base64"])
        self.assertGreater(len(raw), 100)

        # Broadcasting a Memo-only transaction succeeds cleanly
        sent = inscribe_agent.broadcast_signed_memo_tx(built["unsigned_tx_base64"], rpc_fn=fake_rpc)
        self.assertEqual(sent["signature"], "5" * 87)
        self.assertIn("explorer.solana.com/tx/", sent["explorer_url"])

        # Security guard: non-Memo program instructions MUST be rejected
        payer_pk = Pubkey.from_string(ATTACKER_SOL)
        sys_prog = Pubkey.from_string("11111111111111111111111111111111")
        bad_ix = Instruction(sys_prog, b"\x00\x00\x00\x00", [AccountMeta(payer_pk, True, True)])
        bad_tx = Transaction.new_unsigned(Message.new_with_blockhash([bad_ix], payer_pk, Hash.default()))
        bad_b64 = base64.b64encode(bytes(bad_tx)).decode("ascii")
        with self.assertRaises(ValueError):
            inscribe_agent.broadcast_signed_memo_tx(bad_b64, rpc_fn=fake_rpc)


class AnalystProfileTests(unittest.TestCase):
    def test_profile_upsert_and_merged_activity_feed(self):
        import tempfile
        import cases

        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / "cases.sqlite3"
            cases.save_thread(
                {"title": "Trace Pump.fun rug", "messages": [{"role": "user", "text": "check mint"}], "evidence": ["E1"]},
                owner_wallet=ATTACKER_SOL,
                store=store,
            )
            cases.upsert_label(DEPOSIT_SOL, "Suspect Deposit", category="attacker", owner_wallet=ATTACKER_SOL, store=store)
            updated = cases.upsert_profile(
                {"display_name": "Captain Bishop", "handle": "@captainbishop", "focus": "Solana Forensics", "bio": "Lean 4 verified traces."},
                owner_wallet=ATTACKER_SOL,
                store=store,
            )
            self.assertTrue(updated["authenticated"])
            self.assertEqual(updated["profile"]["display_name"], "Captain Bishop")
            self.assertEqual(updated["profile"]["handle"], "captainbishop")
            self.assertEqual(updated["counts"]["threads"], 1)
            self.assertEqual(updated["counts"]["labels"], 1)
            self.assertGreaterEqual(len(updated["activity"]), 2)
            kinds = {item["kind"] for item in updated["activity"]}
            self.assertEqual(kinds, {"thread", "label"})


if __name__ == "__main__":
    unittest.main()
