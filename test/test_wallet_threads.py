"""Unit tests for Solana wallet Ed25519 auth and wallet-scoped Anadu investigation threads."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from solders.keypair import Keypair

from cases import (
    claim_local_threads, claim_local_workspace, delete_thread, get_thread, get_workspace_summary,
    list_cases, list_labels, list_threads, list_watchlists, save_case, save_thread, upsert_label, upsert_watch,
)
from wallet_auth import create_challenge, resolve_wallet_from_headers, verify_challenge


class WalletAuthAndThreadsTests(unittest.TestCase):
    def test_ed25519_challenge_sign_and_session(self):
        kp = Keypair()
        wallet = str(kp.pubkey())
        ch = create_challenge(wallet, domain="localhost")
        self.assertEqual(ch["wallet"], wallet)
        sig = kp.sign_message(ch["message"].encode("utf-8"))
        res = verify_challenge(wallet, str(sig), ch["nonce"])
        self.assertTrue(res["authenticated"])
        self.assertEqual(res["wallet"], wallet)
        self.assertTrue(res["token"])

        # Token resolves cleanly from Authorization header
        resolved = resolve_wallet_from_headers({"Authorization": f"Bearer {res['token']}"})
        self.assertEqual(resolved, wallet)

        # Nonce cannot be replayed
        with self.assertRaises(ValueError):
            verify_challenge(wallet, str(sig), ch["nonce"])

    def test_wrong_signature_rejected(self):
        kp1 = Keypair()
        kp2 = Keypair()
        ch = create_challenge(str(kp1.pubkey()), domain="localhost")
        bad_sig = kp2.sign_message(ch["message"].encode("utf-8"))
        with self.assertRaises(ValueError):
            verify_challenge(str(kp1.pubkey()), str(bad_sig), ch["nonce"])

    def test_threads_scoped_by_wallet_and_claimable(self):
        kp_a = Keypair()
        kp_b = Keypair()
        wallet_a = str(kp_a.pubkey())
        wallet_b = str(kp_b.pubkey())
        with TemporaryDirectory() as tmp:
            store = Path(tmp) / "cases.sqlite3"
            local_t = save_thread({
                "title": "WBTC Drain Trace",
                "messages": [{"role": "user", "text": "Trace 0xbf01..."}, {"role": "assistant", "text": "Found 12.7019 WBTC."}],
                "evidence": [{"id": "E1", "tool": "multichain", "key": "0xbf01"}],
                "graph": {"nodes": [{"id": "n1"}], "edges": [], "memos": []},
            }, owner_wallet="local", store=store)
            self.assertEqual(local_t["owner_wallet"], "local")
            self.assertEqual(len(list_threads(owner_wallet="local", store=store)["threads"]), 1)
            self.assertEqual(len(list_threads(owner_wallet=wallet_a, store=store)["threads"]), 0)

            claimed = claim_local_threads(wallet_a, thread_ids=[local_t["id"]], store=store)
            self.assertEqual(claimed["claimed"], 1)
            self.assertEqual(len(list_threads(owner_wallet=wallet_a, store=store)["threads"]), 1)
            self.assertEqual(len(list_threads(owner_wallet="local", store=store)["threads"]), 0)

            # Wallet B cannot read or delete Wallet A's thread
            with self.assertRaises(LookupError):
                get_thread(local_t["id"], owner_wallet=wallet_b, store=store)
            with self.assertRaises(LookupError):
                delete_thread(local_t["id"], owner_wallet=wallet_b, store=store)

            # Wallet A can read and delete
            loaded = get_thread(local_t["id"], owner_wallet=wallet_a, store=store)
            self.assertEqual(loaded["title"], "WBTC Drain Trace")
            self.assertEqual(len(loaded["messages"]), 2)
            delete_thread(local_t["id"], owner_wallet=wallet_a, store=store)
            self.assertEqual(len(list_threads(owner_wallet=wallet_a, store=store)["threads"]), 0)

    def test_full_workspace_scoping_and_claim(self):
        kp_a = Keypair()
        kp_b = Keypair()
        wallet_a = str(kp_a.pubkey())
        wallet_b = str(kp_b.pubkey())
        sample_addr = str(Keypair().pubkey())
        with TemporaryDirectory() as tmp:
            store = Path(tmp) / "cases.sqlite3"
            save_thread({"title": "Local Thread", "messages": [{"role": "user", "text": "hi"}]}, owner_wallet="local", store=store)
            save_case({"title": "Local Canvas", "graph": {"nodes": [{"id": sample_addr}], "edges": []}}, owner_wallet="local", store=store)
            upsert_label(sample_addr, "Suspect Hot Wallet", owner_wallet="local", store=store)
            upsert_watch(sample_addr, label="Hot Watch", owner_wallet="local", store=store)

            claimed = claim_local_workspace(wallet_a, store=store)
            self.assertEqual(claimed["claimed"], {"threads": 1, "cases": 1, "labels": 1, "watchlists": 1})

            ws_a = get_workspace_summary(owner_wallet=wallet_a, store=store)
            self.assertTrue(ws_a["authenticated"])
            self.assertEqual(ws_a["counts"], {"threads": 1, "cases": 1, "labels": 1, "watchlists": 1})

            # Wallet B sees zero of Wallet A's workspace data
            ws_b = get_workspace_summary(owner_wallet=wallet_b, store=store)
            self.assertEqual(ws_b["counts"], {"threads": 0, "cases": 0, "labels": 0, "watchlists": 0})
            self.assertEqual(len(list_cases(owner_wallet=wallet_b, store=store)["cases"]), 0)
            self.assertEqual(len(list_labels(owner_wallet=wallet_b, store=store)["labels"]), 0)
            self.assertEqual(len(list_watchlists(owner_wallet=wallet_b, store=store)["watchlists"]), 0)


if __name__ == "__main__":
    unittest.main()
