from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from solders.pubkey import Pubkey
from solders.signature import Signature


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from evidence import SYSTEM
from wallet_archive import wallet_archive


WALLET, CLOSED, COUNTERPARTY, MINT = (str(Pubkey.from_bytes(bytes([n]) * 32)) for n in range(11, 15))
RECENT, OLDER = (str(Signature.from_bytes(bytes([n]) * 64)) for n in (9, 10))


class WalletArchiveTests(unittest.TestCase):
    def test_resumes_through_a_closed_token_account_and_deduplicates_shared_receipts(self):
        requests = []

        def read(method, args):
            key, options = args[0], args[-1]
            requests.append((method, key, options.get("before")))
            if method == "getTokenAccountsByOwner":
                return {"context": {"slot": 100}, "value": []}
            if method == "getSignaturesForAddress":
                if options.get("before"):
                    return []
                rows = [{"signature": RECENT, "slot": 10, "err": None}]
                return rows if key == WALLET else [*rows, {"signature": OLDER, "slot": 9, "err": {"failed": True}}]
            if method == "getTransaction":
                return {"slot": 10, "transaction": {"signatures": [RECENT], "message": {
                    "accountKeys": [{"pubkey": COUNTERPARTY, "signer": True}, {"pubkey": WALLET}, {"pubkey": CLOSED}],
                    "instructions": [{"programId": SYSTEM, "parsed": {
                        "type": "transfer", "info": {"source": COUNTERPARTY, "destination": WALLET, "lamports": 40},
                    }}],
                }}, "meta": {"err": None, "preTokenBalances": [{"accountIndex": 2, "owner": WALLET, "mint": MINT}],
                             "postTokenBalances": []}}
            raise AssertionError(method)

        with TemporaryDirectory() as folder:
            store = Path(folder) / "archive.sqlite3"
            first = wallet_archive(WALLET, pages=1, receipts=1, store=store, read=read)
            self.assertFalse(first["coverage"]["all_discovered_sources_exhausted"])
            self.assertEqual(first["counterparties"][0]["counterparty"], COUNTERPARTY)
            result = wallet_archive(WALLET, pages=5, receipts=5, store=store, read=read)
            cached = wallet_archive(WALLET, store=store, read=lambda *_: self.fail("Archive reads must be local."))
        self.assertEqual(cached, result)
        self.assertTrue(result["coverage"]["all_discovered_sources_exhausted"])
        self.assertEqual(result["coverage"]["receipt_counts"], {"failed": 1, "indexed": 1})
        self.assertEqual(set(result["events"][0]["observed_via"]), {WALLET, CLOSED})
        self.assertEqual(sum(method == "getTransaction" for method, _, _ in requests), 1)
        self.assertIn(("getSignaturesForAddress", CLOSED, OLDER), requests)
