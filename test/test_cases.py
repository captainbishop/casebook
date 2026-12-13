from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from cases import (
    check_watchlist, delete_case, delete_label, delete_watch,
    get_case, list_cases, list_labels, list_watchlists,
    pin_case_item, save_case, upsert_label, upsert_watch,
)


ADDR_A = "whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc"
ADDR_B = "HJPjoWUrhoZzkNfRpHuieeFk9WcZWjwy6PBjZ81ngndJ"
EVM_ADDR = "0x076e8513e62c7779f0d6a97b59e6ae10d418b4a3"


class CaseAndWatchlistTests(unittest.TestCase):
    def test_case_lifecycle_and_pinning_persists_in_sqlite(self):
        with TemporaryDirectory() as tmp:
            store = Path(tmp) / "cases.sqlite3"
            created = save_case({
                "title": "Hylo Exploit Trace",
                "summary": "11 flash-loan rounds draining Earn Pool.",
                "graph": {"nodes": [{"id": ADDR_A, "label": "Pool"}], "edges": [], "memos": []},
            }, store=store)
            cid = created["id"]
            self.assertEqual(list_cases(store=store)["cases"][0]["node_count"], 1)
            updated = pin_case_item(cid, {"kind": "transaction", "signature": "sig1", "note": "Step 1"}, store=store)
            self.assertEqual(len(updated["items"]), 1)
            self.assertEqual(get_case(cid, store=store)["items"][0]["note"], "Step 1")
            delete_case(cid, store=store)
            self.assertEqual(list_cases(store=store)["cases"], [])

    def test_custom_labels_support_solana_and_evm_addresses(self):
        with TemporaryDirectory() as tmp:
            store = Path(tmp) / "cases.sqlite3"
            row = upsert_label(EVM_ADDR, "Exploiter Consolidation", category="exploiter", color="#f43f5e", store=store)
            self.assertEqual(row["origin"], "user_label")
            upsert_label(ADDR_A, "Orca Program", category="protocol", store=store)
            labels = list_labels(store=store)["labels"]
            self.assertEqual(len(labels), 2)
            delete_label(EVM_ADDR, store=store)
            self.assertEqual(len(list_labels(store=store)["labels"]), 1)

    def test_watchlist_tracks_cursor_and_returns_new_events(self):
        with TemporaryDirectory() as tmp:
            store = Path(tmp) / "cases.sqlite3"
            upsert_watch(ADDR_B, label="Whirlpool Watch", list_name="DeFi", min_sol=1.5, store=store)
            self.assertEqual(len(list_watchlists(store=store)["watchlists"]), 1)

            calls = []
            def fake_history(addr, until=None):
                calls.append((addr, until))
                if until is None:
                    return {"events": [{"signature": "sig_latest", "slot": 480500001}]}
                return {"events": []}

            first = check_watchlist(store=store, history_fn=fake_history)
            self.assertEqual(first["results"][0]["new_count"], 1)
            self.assertEqual(first["results"][0]["latest_slot"], 480500001)
            second = check_watchlist(store=store, history_fn=fake_history)
            self.assertEqual(second["results"][0]["new_count"], 0)
            self.assertEqual(calls[1], (ADDR_B, "sig_latest"))
            delete_watch(ADDR_B, store=store)
            self.assertEqual(list_watchlists(store=store)["watchlists"], [])


if __name__ == "__main__":
    unittest.main()
