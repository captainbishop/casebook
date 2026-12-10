from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from market import address_activity, market_brief
from benchmark import aligned_returns


FIRST = "H9bSW2VTrRU7LuT5Zo5XEx3uuGhLDTeAJdEUxQX39314"
SECOND = "EkXxonwVB27DoBqSEnYYjNPmF83trANHNZkq6ffkRA62"


def fill(key, actor, direction, usd, instrument, time):
    return {"id": key, "actor": actor, "direction": direction, "usd": usd,
            "instrument": instrument, "time": time, "slot": time, "signature": None}


class MarketTests(unittest.TestCase):
    def test_benchmark_uses_matching_closed_prices_and_relative_returns(self):
        candles = [[3540, 2, 2, 2, 2, 1], [7140, 4, 4, 4, 4, 1], [7200, 100, 100, 100, 100, 1]]
        sol = [[3600000, 2], [7200000, 2.5], [7260000, 1]]
        data = aligned_returns(candles, sol, 7202)
        self.assertEqual((data["start"], data["end"]), (3600, 7200))
        self.assertEqual(data["token_return_usd"], 1)
        self.assertEqual(data["sol_return_usd"], 0.25)
        self.assertAlmostEqual(data["token_return_sol"], 0.6)
        self.assertIsNone(aligned_returns(candles, sol[1:], 7202))
        self.assertIsNone(aligned_returns(candles, sol, 7600))

    def test_spot_compares_gross_and_net_across_all_senders(self):
        records = [fill("a", FIRST, 1, 100, "mint", 10), fill("b", FIRST, -1, 95, "mint", 11),
                   fill("c", SECOND, -1, 3, "mint", 11)]
        brief = market_brief("Spot", records)
        self.assertEqual(brief["figures"]["turnover_usd"], 198)
        self.assertEqual(brief["figures"]["net_buy_usd"], 2)
        self.assertEqual(brief["figures"]["two_sided_senders"], 1)
        self.assertEqual(brief["figures"]["senders"], 2)

    def test_perp_flow_changes_direction_after_dominant_taker_is_excluded(self):
        records = [fill("a", FIRST, -1, 100, "SOL-PERP", 10),
                   fill("b", SECOND, 1, 90, "SOL-PERP", 11)]
        figures = market_brief("Perps", records)["figures"]
        self.assertEqual(figures["top_subaccount"], FIRST)
        self.assertEqual(figures["net_long_usd"], -10)
        self.assertEqual(figures["other_net_long_usd"], 90)

    def test_prediction_groups_complementary_sides_of_the_same_contract(self):
        records = [fill("a", FIRST, 1, 80, "one YES", 10),
                   fill("b", SECOND, 1, 70, "one NO", 11),
                   fill("c", SECOND, 1, 100, "two NO", 12)]
        figures = market_brief("Prediction", records)["figures"]
        self.assertEqual((figures["contract"], figures["turnover_usd"], figures["owners"]), ("one", 150, 2))
        self.assertEqual(figures["contract_fills"], 2)

    def test_address_search_preserves_roles_and_inclusive_time_boundary(self):
        snapshot = {"captured_at": "2026-12-01T00:00:00+00:00", "tapes": [
            {"name": "SOL/USDC", "market": "Spot", "role": "reported sender", "source": "spot",
             "records": [fill("a", FIRST, 1, 10, "mint", 10), fill("b", SECOND, 1, 11, "mint", 11)]},
            {"name": "SOL-PERP", "market": "Perps", "role": "taker subaccount", "source": "perps",
             "records": [fill("c", FIRST, -1, 20, "SOL-PERP", 12)]}
        ]}
        result = address_activity(snapshot, FIRST, 12)
        self.assertEqual([(r["id"], r["role"]) for r in result["records"]],
                         [("c", "taker subaccount"), ("a", "reported sender")])
        self.assertEqual([r["id"] for r in address_activity(snapshot, FIRST, 11)["records"]], ["a"])
        self.assertEqual(address_activity(snapshot, FIRST, 9)["records"], [])
        with self.assertRaises(ValueError):
            address_activity(snapshot, "unknown", 12)
