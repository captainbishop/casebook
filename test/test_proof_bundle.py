"""Unit and Lean 4 integration tests for verifiable proof bundles and signed case publishing."""

from copy import deepcopy
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from solders.keypair import Keypair

from proof_bundle import (
    ATTESTATION_SCHEME,
    SCHEMA_VERSION,
    _compute_digests,
    build_signing_message,
    delete_published_bundle,
    get_published_bundle,
    list_published_bundles,
    prepare_bundle,
    publish_bundle,
    verify_bundle,
)


def _sample_payload():
    return {
        "title": "WBTC Drain Split Verification",
        "summary": "Verified 12.701724 WBTC split across two downstream wallets.",
        "category": "incident",
        "question": "Trace 0xbf01878d90c2d483f6bf948b4518267f59421c9f0b89b627b6dd7803f3b478e0",
        "answer": "Decoded 12.701724 WBTC drain split across 2 outputs.",
        "model": "anadu-round8",
        "observations": [
            {
                "evidence": "E1",
                "request": {"tool": "multichain", "chain": "ethereum", "key": "0xbf01878d"},
                "result": {
                    "chain": "ethereum",
                    "kind": "tx",
                    "block": 26617463,
                    "status": "ok",
                    "token_transfers": [
                        {"symbol": "WBTC", "amount_ui": "6.3"},
                        {"symbol": "WBTC", "amount_ui": "6.401724"},
                    ],
                },
            },
            {
                "proof": {
                    "kind": "signed_sum",
                    "status": "verified",
                    "theorem": "Casebook.signedSumVerifiedIff",
                    "checker": "Lean 4",
                    "terms": [630000000, 640172400],
                    "value": 1270172400,
                }
            },
        ],
        "graph": {
            "nodes": [{"id": "0x1111"}, {"id": "0x2222"}],
            "edges": [{"source": "0x1111", "target": "0x2222", "asset": "WBTC"}],
            "memos": [],
        },
        "report": {
            "posts": ["1/ Forensic Investigation Summary\nVerified 12.701724 WBTC drain."],
            "social_posts": ["1/1 Verified 12.701724 WBTC drain in Lean 4."],
            "thread_text": "1/ Forensic Investigation Summary\nVerified 12.701724 WBTC drain.",
            "markdown": "# WBTC Drain Split Verification\nVerified.",
            "receipt_count": 1,
            "proof_count": 1,
        },
    }


class ProofBundleTests(unittest.TestCase):
    def test_signed_bundle_publish_and_verify_with_lean4(self):
        kp = Keypair()
        wallet = str(kp.pubkey())
        prep = prepare_bundle(_sample_payload(), author_wallet=wallet)
        bundle = prep["bundle"]
        self.assertEqual(bundle["schema"], SCHEMA_VERSION)
        self.assertTrue(prep["signing_message"])

        sig = str(kp.sign_message(prep["signing_message"].encode("utf-8")))
        att = {"scheme": ATTESTATION_SCHEME, "wallet": wallet, "signature": sig}

        with TemporaryDirectory() as tmp:
            store = Path(tmp) / "cases.sqlite3"
            pub = publish_bundle({"bundle": bundle}, owner_wallet=wallet, attestation=att, store=store)
            ver = pub["verification"]
            self.assertEqual(ver["verdict"], "verified")
            self.assertTrue(ver["verified"])
            self.assertTrue(ver["signed"])
            self.assertTrue(ver["integrity"]["ok"])
            self.assertTrue(ver["receipts"]["ok"])
            self.assertEqual(ver["receipts"]["matched"], 1)
            self.assertTrue(ver["signature"]["ok"])
            self.assertEqual(ver["signature"]["wallet"], wallet)
            self.assertTrue(ver["lean"]["ok"])
            self.assertTrue(ver["lean"]["lean_available"])
            self.assertEqual(ver["lean"]["checked"], 1)
            self.assertEqual(ver["lean"]["verified"], 1)

            fetched = get_published_bundle(bundle["bundle_id"], verify=True, run_lean=True, store=store)
            self.assertEqual(fetched["verification"]["verdict"], "verified")
            self.assertEqual(fetched["share_hash"], f"#case/{bundle['bundle_id']}")

    def test_tampered_receipt_fails_integrity_and_signature(self):
        kp = Keypair()
        wallet = str(kp.pubkey())
        prep = prepare_bundle(_sample_payload(), author_wallet=wallet)
        sig = str(kp.sign_message(prep["signing_message"].encode("utf-8")))
        signed_bundle = deepcopy(prep["bundle"])
        signed_bundle["attestation"] = {"scheme": ATTESTATION_SCHEME, "wallet": wallet, "signature": sig}

        tampered = deepcopy(signed_bundle)
        tampered["payload"]["receipts"][0]["result"]["block"] = 99999999

        ver = verify_bundle(tampered, run_lean=True)
        self.assertEqual(ver["verdict"], "tampered")
        self.assertFalse(ver["verified"])
        self.assertFalse(ver["receipts"]["ok"])
        self.assertIn("E1", ver["receipts"]["mismatched_ids"])
        self.assertFalse(ver["integrity"]["ok"])
        self.assertFalse(ver["signature"]["ok"])

    def test_wrong_key_or_wallet_mismatch_rejected(self):
        kp1 = Keypair()
        kp2 = Keypair()
        wallet1 = str(kp1.pubkey())
        wallet2 = str(kp2.pubkey())
        prep = prepare_bundle(_sample_payload(), author_wallet=wallet1)
        wrong_sig = str(kp2.sign_message(prep["signing_message"].encode("utf-8")))

        with TemporaryDirectory() as tmp:
            store = Path(tmp) / "cases.sqlite3"
            # Signature made by kp2 claiming wallet1 fails Ed25519 verification
            with self.assertRaises(ValueError):
                publish_bundle(
                    {"bundle": prep["bundle"]},
                    owner_wallet=wallet1,
                    attestation={"scheme": ATTESTATION_SCHEME, "wallet": wallet1, "signature": wrong_sig},
                    store=store,
                )
            # Signature valid for kp2 but owner_wallet is wallet1 fails owner match
            prep2 = prepare_bundle(_sample_payload(), author_wallet=wallet2)
            sig2 = str(kp2.sign_message(prep2["signing_message"].encode("utf-8")))
            with self.assertRaises(ValueError):
                publish_bundle(
                    {"bundle": prep2["bundle"]},
                    owner_wallet=wallet1,
                    attestation={"scheme": ATTESTATION_SCHEME, "wallet": wallet2, "signature": sig2},
                    store=store,
                )

    def test_lean4_catches_forged_proof_even_with_valid_hashes_and_signature(self):
        kp = Keypair()
        wallet = str(kp.pubkey())
        forged_payload = _sample_payload()
        forged_payload["observations"][1]["proof"] = {
            "kind": "signed_sum",
            "status": "verified",
            "theorem": "Casebook.signedSumVerifiedIff",
            "checker": "Lean 4",
            "terms": [10, 20],
            "value": 999,
        }
        prep = prepare_bundle(forged_payload, author_wallet=wallet)
        bundle = prep["bundle"]
        # Recompute exact digests & sign with valid Ed25519 key so hashes and signature are 100% valid
        bundle["digests"] = _compute_digests(bundle["title"], bundle["summary"], bundle["category"], bundle["payload"])
        msg = build_signing_message(
            bundle["digests"]["bundle_sha256"],
            bundle["digests"]["receipts_merkle_root"],
            bundle["title"],
            wallet,
        )
        sig = str(kp.sign_message(msg.encode("utf-8")))
        bundle["attestation"] = {"scheme": ATTESTATION_SCHEME, "wallet": wallet, "signature": sig}

        ver = verify_bundle(bundle, run_lean=True)
        self.assertTrue(ver["integrity"]["ok"])
        self.assertTrue(ver["receipts"]["ok"])
        self.assertTrue(ver["signature"]["ok"])
        self.assertFalse(ver["lean"]["ok"])
        self.assertEqual(ver["lean"]["status"], "contradicted")
        self.assertEqual(ver["verdict"], "tampered")

        with TemporaryDirectory() as tmp:
            store = Path(tmp) / "cases.sqlite3"
            with self.assertRaises(ValueError):
                publish_bundle({"bundle": bundle}, owner_wallet=wallet, attestation=bundle["attestation"], store=store)

    def test_unsigned_publish_public_read_and_owner_scoped_delete(self):
        other_wallet = str(Keypair().pubkey())
        with TemporaryDirectory() as tmp:
            store = Path(tmp) / "cases.sqlite3"
            pub = publish_bundle(_sample_payload(), owner_wallet="local", store=store)
            bid = pub["bundle"]["bundle_id"]
            self.assertEqual(pub["verification"]["verdict"], "verified_unsigned")
            self.assertTrue(pub["verification"]["verified"])
            self.assertFalse(pub["verification"]["signed"])

            public_list = list_published_bundles(owner_wallet=None, store=store)["bundles"]
            self.assertEqual(len(public_list), 1)
            self.assertEqual(public_list[0]["bundle_id"], bid)

            other_list = list_published_bundles(owner_wallet=other_wallet, store=store)["bundles"]
            self.assertEqual(len(other_list), 0)

            with self.assertRaises(LookupError):
                delete_published_bundle(bid, owner_wallet=other_wallet, store=store)

            deleted = delete_published_bundle(bid, owner_wallet="local", store=store)
            self.assertEqual(deleted["deleted"], bid)
            self.assertEqual(len(list_published_bundles(owner_wallet=None, store=store)["bundles"]), 0)


if __name__ == "__main__":
    unittest.main()
