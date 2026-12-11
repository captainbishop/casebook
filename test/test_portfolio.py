import os
from io import BytesIO
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from solders.pubkey import Pubkey


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from evidence import SPL_PROGRAMS, rpc as remote_rpc
from portfolio import portfolio


OWNER, TOKEN_A, TOKEN_B, TOKEN_C, PRICED, UNPRICED = (
    str(Pubkey.from_bytes(bytes([n]) * 32)) for n in range(15, 21)
)
PROGRAM = sorted(SPL_PROGRAMS)[0]


def rpc(method, args):
    if method == "getBalance":
        return {"context": {"slot": 97}, "value": 2_000_000_000}
    program = args[1]["programId"]
    records = [(TOKEN_A, PRICED, "1000250"), (TOKEN_B, PRICED, "2000000"), (TOKEN_C, UNPRICED, "50")]
    return {"context": {"slot": 98}, "value": [
        {"pubkey": token, "account": {"owner": program, "data": {"parsed": {"type": "account", "info": {
            "owner": OWNER, "mint": mint, "tokenAmount": {"amount": amount, "decimals": 6},
        }}}}} for token, mint, amount in (records if program == PROGRAM else [])
    ]}


class PortfolioTests(unittest.TestCase):
    def test_large_inventory_response_keeps_other_wallet_evidence_visible(self):
        def read(method, args):
            if method == "getTokenAccountsByOwner" and args[1]["programId"] == PROGRAM:
                with patch("evidence.RPC_RESPONSE_LIMIT", 5), patch("evidence.urlopen", return_value=BytesIO(b"x" * 6)):
                    return remote_rpc(method, args)
            return rpc(method, args)

        with patch.dict(os.environ, {"COINGECKO_PRO_API_KEY": ""}):
            report = portfolio(OWNER, read=read, market=lambda *args, **kwargs: {"solana": {"usd": 10}},
                               positions=False)
        self.assertEqual(report["balance_coverage"][PROGRAM]["status"], "unavailable")
        self.assertEqual(report["balance_coverage"]["sol"]["status"], "observed")
        self.assertEqual(report["valuation_status"], "partial")
        self.assertEqual(report["priced_wallet_assets_usd"], "20.000000000")

    def test_aggregates_accounts_and_keeps_unpriced_holdings_and_positions_visible(self):
        def market(url, query=None, *, headers=None):
            self.assertIsNone(headers)
            if url.endswith("/simple/price"):
                self.assertEqual(query["ids"], "solana")
                return {"solana": {"usd": "10", "last_updated_at": 25}}
            self.assertIn(PRICED, url)
            self.assertIn(UNPRICED, url)
            return {"data": [{"attributes": {"address": PRICED, "symbol": "PRC", "price_usd": "2.5"}},
                             {"attributes": {"address": UNPRICED, "symbol": "NONE", "price_usd": None}}]}

        with patch.dict(os.environ, {"COINGECKO_PRO_API_KEY": ""}), patch(
                "portfolio.kamino_positions", return_value={"sections": {"lending": {"positions": [{"id": "position"}]}}}):
            report = portfolio(OWNER, read=rpc, market=market, analytics=True)

        self.assertEqual(report["priced_wallet_assets_usd"], "27.500625000")
        self.assertEqual(report["unpriced_assets"], 1)
        self.assertEqual(report["valuation_status"], "partial")
        self.assertEqual(report["coingecko_wallet"]["status"], "api_key_required")
        self.assertEqual(report["protocol_positions"]["kamino"]["status"], "reported")
        _, priced, unpriced = report["assets"]
        self.assertEqual(priced["atomic"], "3000250")
        self.assertEqual(len(priced["accounts"]), 2)
        self.assertIsNone(unpriced["value_usd"])

    def test_independently_requests_solana_balances_and_pnl_on_analyst_access(self):
        requests = []

        def market(url, query=None, *, headers=None):
            requests.append((url, query, headers))
            if "/wallets/" in url:
                return {"data": {"attributes": {"wallet_address": OWNER}}}
            if url.endswith("/simple/price"):
                return {"solana": {"usd": 10}}
            return {"data": []}

        with patch.dict(os.environ, {"COINGECKO_PRO_API_KEY": "example-test-value"}):
            report = portfolio(OWNER, read=rpc, market=market, analytics=True, positions=False)
        reports = report["coingecko_wallet"]["sections"]
        self.assertEqual({section: data["status"] for section, data in reports.items()},
                         {"balances": "reported", "pnl": "reported"})
        self.assertEqual([query["networks"] for url, query, _ in requests if "/wallets/" in url], ["solana", "solana"])
        self.assertTrue(all(url.startswith("https://pro-api.coingecko.com/") for url, _, _ in requests))
