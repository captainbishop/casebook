import sys
import unittest
from pathlib import Path
from urllib.error import URLError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from multichain import inspect_bitcoin_address  # noqa: E402

ADDR = "bc1qxy2kgdygjrsqtzq2n0yrf2493p83kkfjhx0wlh"


class BitcoinFallbackTests(unittest.TestCase):
    def test_primary_provider_used_when_available(self):
        def fetch(url):
            if url.endswith("/txs"):
                return []
            return {"chain_stats": {"funded_txo_sum": 5000, "spent_txo_sum": 1000, "tx_count": 2}, "mempool_stats": {}}

        out = inspect_bitcoin_address(ADDR, fetch_fn=fetch)
        self.assertEqual(out["provider"], "https://mempool.space/api")
        self.assertEqual(out["balance_atomic"], "4000")

    def test_falls_back_to_blockchain_info_when_esplora_providers_fail(self):
        calls = []

        def fetch(url):
            calls.append(url)
            if "blockchain.info" in url:
                return {
                    "final_balance": 150000000,
                    "total_received": 200000000,
                    "total_sent": 50000000,
                    "n_tx": 3,
                    "txs": [{
                        "hash": "ab" * 32,
                        "block_height": 800000,
                        "time": 1700000000,
                        "fee": 1200,
                        "inputs": [{"prev_out": {"addr": "other", "value": 70000}}],
                        "out": [{"addr": ADDR, "value": 60000}],
                    }],
                }
            raise URLError("timed out")

        out = inspect_bitcoin_address(ADDR, fetch_fn=fetch)
        self.assertEqual(out["provider"], "https://blockchain.info")
        self.assertEqual(out["balance_atomic"], "150000000")
        self.assertEqual(out["balance_native"], 1.5)
        self.assertEqual(out["tx_count"], 3)
        self.assertEqual(out["transactions"][0]["net_sats"], 60000)
        self.assertTrue(out["transactions"][0]["confirmed"])
        self.assertTrue(any("mempool.space" in c for c in calls))
        self.assertTrue(any("blockstream.info" in c for c in calls))
        for key in ("chain", "kind", "address", "symbol", "mempool_delta_sats", "funded_sats_total", "spent_sats_total", "sources"):
            self.assertIn(key, out)

    def test_raises_when_every_provider_fails(self):
        def fetch(url):
            raise URLError("down")

        with self.assertRaises(RuntimeError):
            inspect_bitcoin_address(ADDR, fetch_fn=fetch)


if __name__ == "__main__":
    unittest.main()
