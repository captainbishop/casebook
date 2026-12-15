"""Unit tests for the 26-tool investigator stack & Hylo Exploit case modules."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from attribution import attribute_address
from bridge_agg import aggregate_bridge, check_debridge, check_mayan, check_relay, check_socket
from graph_engine import assemble_graph_from_observations, auto_trace, build_hylo_case, compute_node_markers, expand_node_graph, export_mermaid, export_obsidian_canvas
from impersonator import inspect_view_as
from multichain import detect_identifier, flag_evm_poisoning, inspect_bitcoin_address, inspect_evm_address, inspect_tron_address
from native_osint import capture_local_snapshot, inspect_ip_or_domain, list_local_snapshots, resolve_identity
from osint_hub import decode_discord_snowflake, list_osint_records, provider_catalog, query_osint, save_osint_record
from pnl_engine import SOL_MINT, compute_pnl, export_pnl_csv
from sql_studio import query_dune, run_local_sql
from wallet_feed import build_multi_wallet_feed, classify_event
from web_archive import archive_today_lookup, archive_url, wayback_lookup


class InvestigatorStackTests(unittest.TestCase):
    def test_multichain_detection_and_evm_poisoning_flag(self):
        self.assertEqual(detect_identifier("0x076E8513e62C7779f0D6a97B59e6AE10d418b4A3")[:2], ("ethereum", "address"))
        self.assertEqual(detect_identifier("0x80d7ae0493063c06a46f91b92690c9fb35c3c03f9388da9af028994394b3baf6")[:2], ("ethereum", "tx"))
        self.assertEqual(detect_identifier("bc1qxy2kgdygjrsqtzq2n0yrf2493p83kkfjhx0wlh")[:2], ("bitcoin", "address"))
        self.assertEqual(detect_identifier("TNPeeaaFB7K9cmo4uQpcU32zGK8G1NYqeL")[:2], ("tron", "address"))
        self.assertEqual(detect_identifier("7FLVBYpdyw8oXjzRSjAGKwfzumE5GjY6y9WM5xqMFoXE")[:2], ("solana", "address"))

        txs = [
            {"hash": "0xreal", "from": "0x151355702244245a88d00ae2ce6c9d2d1d6b31ae",
             "to": "0x076E8513e62C7779f0D6a97B59e6AE10d418b4A3", "value_wei": str(1000 * 10**18)},
            {"hash": "0xspoof", "from": "0x076E97cBbb0833cfc0Be4c859cce86860fA6b4A3",
             "to": "0x151355702244245a88d00ae2ce6c9d2d1d6b31ae", "value_wei": str(10**9)},
        ]
        alerts = flag_evm_poisoning("0x151355702244245a88d00ae2ce6c9d2d1d6b31ae", txs)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["spoof_address"], "0x076E97cBbb0833cfc0Be4c859cce86860fA6b4A3")
        self.assertEqual(txs[1]["poisoning_flag"]["reason"], "lookalike_vanity_dust")

    def test_multichain_evm_btc_tron_mocked_reads(self):
        def fake_rpc(chain, method, params):
            return {"eth_getBalance": hex(2 * 10**18), "eth_getTransactionCount": "0x7",
                    "eth_getCode": "0x", "eth_blockNumber": "0x100"}[method]

        def fake_fetch(url, headers=None):
            if "transactions" in url and "blockscout" in url:
                return {"items": [{"hash": "0x" + "a" * 64, "block_number": 250, "timestamp": "2026-12-12T08:00:00Z",
                                   "status": "ok", "from": {"hash": "0x151355702244245a88d00ae2ce6c9d2d1d6b31ae"},
                                   "to": {"hash": "0x076E8513e62C7779f0D6a97B59e6AE10d418b4A3"}, "value": str(10**18)}]}
            if "token-balances" in url:
                return [{"token": {"symbol": "DAI", "decimals": "18", "address_hash": "0xdai"}, "value": str(67221 * 10**18)}]
            if "blockscout" in url:
                return {"name": None}
            if "mempool.space" in url and url.endswith("/txs"):
                return [{"txid": "b" * 64, "status": {"confirmed": True, "block_height": 900000, "block_time": 1797000000},
                         "fee": 500, "vin": [], "vout": [{"scriptpubkey_address": "bc1qxy2kgdygjrsqtzq2n0yrf2493p83kkfjhx0wlh", "value": 150000000}]}]
            if "mempool.space" in url:
                return {"chain_stats": {"funded_txo_sum": 150000000, "spent_txo_sum": 50000000, "tx_count": 3},
                        "mempool_stats": {"funded_txo_sum": 0, "spent_txo_sum": 0, "tx_count": 0}}
            if "trongrid" in url and "trc20" in url:
                return {"data": [{"transaction_id": "c" * 64, "block_timestamp": 1797000000000, "from": "T1", "to": "T2",
                                  "value": "5000000", "token_info": {"symbol": "USDT", "decimals": 6}}]}
            return {"data": [{"balance": 12000000, "trc20": [{"TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t": "5000000"}]}]}

        evm = inspect_evm_address("0x076E8513e62C7779f0D6a97B59e6AE10d418b4A3", rpc_fn=fake_rpc, fetch_fn=fake_fetch)
        self.assertEqual(evm["balance_native"], 2.0)
        self.assertEqual(evm["tokens"][0]["symbol"], "DAI")

        btc = inspect_bitcoin_address("bc1qxy2kgdygjrsqtzq2n0yrf2493p83kkfjhx0wlh", fetch_fn=fake_fetch)
        self.assertEqual(btc["balance_native"], 1.0)
        self.assertEqual(btc["transactions"][0]["net_btc"], 1.5)

        tron = inspect_tron_address("TNPeeaaFB7K9cmo4uQpcU32zGK8G1NYqeL", fetch_fn=fake_fetch)
        self.assertEqual(tron["balance_native"], 12.0)
        self.assertEqual(tron["transactions"][0]["token"], "USDT")

    def test_bridge_aggregator_mayan_relay_socket_debridge(self):
        sig = "4Q8YuFG241guzDtcq96V61Z959guNa68e2MKPCytjeRPQ6sC8Q9D2S7Y63ywKBbaJvEJeqBtZx6oJfzcnnxBcsWw"

        def fake_fetch(url, headers=None):
            if "mayan.finance" in url:
                return {"orderId": "SWIFT_V2_0x32a4", "status": "ORDER_UNLOCKED", "sourceChain": "1", "destChain": "2",
                        "destAddress": "0x151355702244245a88d00ae2ce6c9d2d1d6b31ae",
                        "fromTokenSymbol": "SOL", "fromAmount": "1109.889", "toTokenSymbol": "ETH", "toAmount": "43.8884",
                        "fulfillTxHash": "0x776d8970"}
            if "relay.link" in url:
                return {"status": "success", "destinationChainId": 1, "txHashes": ["0xrelayfill"]}
            if "dln.trade" in url:
                return {"orderIds": []}
            if "socket.tech" in url:
                return {}
            return {}

        def fake_trace(s):
            return {"slot": 480372954, "instructions": [{
                "program": "99vQwtBwYtrqqD9YSXbdum3KBdxPAVxYTaQ3cfnJSrN2",
                "decoded": {"instruction": "deposit_native",
                            "arguments": {"amount": "1221964299682", "id": list(range(32))},
                            "roles": [{"role": "sender", "address": "7FLVBYpdyw8oXjzRSjAGKwfzumE5GjY6y9WM5xqMFoXE"},
                                      {"role": "vault", "address": "7uTT8Xi5RWXzy7h9XL244GRgEycDYDhLjr3ZyNdXi8pZ"}]},
            }]}

        mayan = check_mayan(sig, fetch_fn=fake_fetch)
        self.assertEqual(mayan["status"], "matched")
        self.assertEqual(mayan["dest_address"], "0x151355702244245a88d00ae2ce6c9d2d1d6b31ae")

        relay = check_relay(sig, trace_fn=fake_trace, fetch_fn=fake_fetch)
        self.assertEqual(relay["status"], "matched")
        self.assertTrue(relay["request_id"].startswith("0x00010203"))

        agg = aggregate_bridge(sig, protocol="mayan", fetch_fn=fake_fetch, trace_fn=fake_trace)
        self.assertEqual(agg["matched_count"], 1)
        self.assertEqual(agg["primary_match"]["protocol"], "Mayan / Wormhole")

    def test_hylo_graph_obsidian_canvas_and_mermaid_export(self):
        case = build_hylo_case()
        self.assertEqual(case["id"], "case-hylo-exploit-2026-12")
        self.assertGreaterEqual(len(case["graph"]["nodes"]), 12)
        self.assertGreaterEqual(len(case["graph"]["edges"]), 12)
        canvas = export_obsidian_canvas(case)
        self.assertGreaterEqual(len(canvas["nodes"]), 14)
        self.assertGreaterEqual(len(canvas["edges"]), 12)
        self.assertTrue(all(n["type"] == "text" for n in canvas["nodes"]))
        mermaid = export_mermaid(case)
        self.assertTrue(mermaid.startswith("flowchart LR"))
        self.assertIn("Relay Depository", mermaid)

    def test_pnl_fifo_lifo_and_missing_cost_basis_warning(self):
        wallet = "7FLVBYpdyw8oXjzRSjAGKwfzumE5GjY6y9WM5xqMFoXE"
        peer = "F7p3dFrjRTbtRp8FRF6qHLomXbKRBzpvBLjtQcfcgmNe"
        transfers = [
            {"signature": "s1", "slot": 100, "asset": SOL_MINT, "decimals": 9, "atomic": str(10 * 10**9),
             "source": peer, "destination": wallet, "price_usd": 100.0},
            {"signature": "s2", "slot": 110, "asset": SOL_MINT, "decimals": 9, "atomic": str(10 * 10**9),
             "source": peer, "destination": wallet, "price_usd": 200.0},
            {"signature": "s3", "slot": 120, "asset": SOL_MINT, "decimals": 9, "atomic": str(10 * 10**9),
             "source": wallet, "destination": peer, "price_usd": 250.0},
            {"signature": "s4", "slot": 130, "asset": SOL_MINT, "decimals": 9, "atomic": str(15 * 10**9),
             "source": wallet, "destination": peer, "price_usd": 250.0},
        ]
        fifo = compute_pnl(wallet, method="fifo", transfers=transfers, prices_usd={SOL_MINT: 250.0}, holdings={})
        lifo = compute_pnl(wallet, method="lifo", transfers=transfers, prices_usd={SOL_MINT: 250.0}, holdings={})
        # s3 sells 10 SOL @ $250: FIFO basis $100 -> +$1,500; LIFO basis $200 -> +$500. s4 exceeds remaining 10 -> missing basis warning!
        self.assertEqual(fifo["totals"]["realized_pnl_usd"], 1500.0)
        self.assertEqual(lifo["totals"]["realized_pnl_usd"], 500.0)
        self.assertEqual(fifo["totals"]["unmatched_warnings"], 1)
        csv_text = export_pnl_csv(fifo)
        self.assertIn("missing_cost_basis", csv_text)

    def test_web_archive_wayback_and_archive_today(self):
        def fake_json(url):
            if "available" in url:
                return {"archived_snapshots": {"closest": {"available": True, "timestamp": "20261212022500",
                                                           "status": "200", "url": "https://web.archive.org/web/20261212022500/https://hylo.so"}}}
            return [["timestamp", "original", "mimetype", "statuscode", "digest", "length"],
                    ["20261212022500", "https://hylo.so", "text/html", "200", "ABC123", "4096"]]

        def fake_text(url):
            return 200, "https://archive.ph/https://hylo.so", "<html>Please complete CAPTCHA</html>"

        res = archive_url("https://hylo.so", check_archive_today=True, fetch_json=fake_json, fetch_text=fake_text)
        self.assertEqual(res["wayback"]["status"], "snapshots_found")
        self.assertEqual(res["wayback"]["captures"][0]["digest"], "ABC123")
        self.assertEqual(res["archive_today"]["status"], "captcha_challenged")
        self.assertEqual(len(res["record_sha256"]), 64)

    def test_sql_studio_readonly_and_dune_guard(self):
        res = run_local_sql("SELECT COUNT(*) AS n FROM market_fills")
        self.assertEqual(res["row_count"], 1)
        self.assertGreater(res["rows"][0]["n"], 100)
        with self.assertRaises(ValueError):
            run_local_sql("DROP TABLE market_fills")
        with self.assertRaises(ValueError):
            run_local_sql("SELECT 1; SELECT 2")
        dune = query_dune("3419983")
        self.assertIn(dune["status"], ("api_key_required", "ok"))

    def test_osint_hub_discord_snowflake_and_evidence_locker(self):
        dec = decode_discord_snowflake("175928847299117063")
        self.assertEqual(dec["status"], "decoded")
        self.assertTrue(dec["created_at_utc"].startswith("2016-04-30T11:18:25"))
        self.assertGreaterEqual(len(provider_catalog()["providers"]), 2)
        with TemporaryDirectory() as tmp:
            store = Path(tmp) / "cases.sqlite3"
            saved = save_osint_record({
                "provider": "custom", "selector_type": "handle", "selector_value": "@example_handle",
                "linked_address": "7FLVBYpdyw8oXjzRSjAGKwfzumE5GjY6y9WM5xqMFoXE",
                "redacted_summary": "Historical username rename observed; requires independent corroboration.",
            }, store=store)
            self.assertEqual(len(saved["record_sha256"]), 64)
            listed = list_osint_records(linked_address="7FLVBYpdyw8oXjzRSjAGKwfzumE5GjY6y9WM5xqMFoXE", store=store)
            self.assertEqual(len(listed["records"]), 1)

    def test_anadu_ens_sns_recognition_and_numbered_forensic_report(self):
        from anadu_chat import extract_seed
        from report_gen import build_investigation_report

        s_ens = extract_seed("Investigate vitalik.eth and check recent ETH transfers")
        self.assertEqual(s_ens.get("ens_domain"), "vitalik.eth")
        s_sns = extract_seed("Who owns toly.sol on Solana?")
        self.assertEqual(s_sns.get("sns_domain"), "toly.sol")

        rep = build_investigation_report(
            "Investigate vitalik.eth",
            "Resolved vitalik.eth to 0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045.",
            [
                {"evidence": "E1", "request": {"tool": "identity", "key": "vitalik.eth", "kind": "ens"},
                 "result": {"kind": "ens_domain", "domain": "vitalik.eth", "ethereum_address": "0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045"}},
                {"evidence": "E2", "request": {"tool": "multichain", "key": "0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045", "chain": "ethereum"},
                 "result": {"chain": "ethereum", "kind": "address", "address": "0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045",
                            "symbol": "ETH", "balance_native": 240.5, "nonce": 1200, "poisoning_alerts": []}},
                {"verify": {"kind": "signed_sum"}, "proof": {"kind": "signed_sum", "status": "verified", "theorem": "Casebook.signedSumVerifiedIff"}},
            ],
            model="anadu-round8",
        )
        self.assertGreaterEqual(rep["post_count"], 4)
        self.assertIn("1/ Forensic Investigation Summary", rep["posts"][0])
        self.assertIn("0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045", rep["thread_text"])
        self.assertEqual(rep["receipt_count"], 2)
        self.assertEqual(rep["proof_count"], 1)

        from anadu_study import converse
        conv_plain = converse("hi", lambda msgs: "Hey! Drop any wallet, .sol/.eth name, or tx and tell me what we're tracing.")
        self.assertEqual(conv_plain["status"], "answered")
        self.assertEqual(conv_plain["observations"], [])
        self.assertIn("Drop any wallet", conv_plain["answer"])

        streamed = []

        def fake_stream_gen(msgs, on_chunk=None):
            if on_chunk:
                on_chunk("thought", "Checking slang context.")
                on_chunk("answer_delta", "Freshies are newly funded wallets.")
            return "Freshies are newly funded wallets."

        conv_stream = converse("gm what are freshies?", fake_stream_gen, on_event=streamed.append)
        self.assertEqual(conv_stream["status"], "answered")
        self.assertEqual(len(conv_stream["thoughts"]), 1)
        self.assertEqual(conv_stream["thoughts"][0]["text"], "Checking slang context.")
        self.assertTrue(any(ev.get("type") == "thought" for ev in streamed))
        self.assertTrue(any(ev.get("type") == "answer_delta" for ev in streamed))

        replies = iter([
            '{"tool":"identity","key":"vitalik.eth","kind":"ens"}',
            "vitalik.eth resolves to 0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045 [E1].",
        ])
        conv_tool = converse(
            "yo check vitalik.eth",
            lambda msgs: next(replies),
            reader=lambda req, p, t: {"kind": "ens_domain", "domain": "vitalik.eth", "ethereum_address": "0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045"},
        )
        self.assertEqual(conv_tool["status"], "answered")
        self.assertEqual(conv_tool["evidence"], ["E1"])
        self.assertIn("0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045", conv_tool["answer"])

    def test_impersonator_and_expanded_attribution(self):
        addr = "7FLVBYpdyw8oXjzRSjAGKwfzumE5GjY6y9WM5xqMFoXE"

        def fake_rpc(method, params):
            if method == "getBalance":
                return {"context": {"slot": 480500000}, "value": 1500000000}
            if method == "getTokenAccountsByOwner":
                if params[1]["programId"] == "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA":
                    return {"value": [{"pubkey": "TokAcct111", "account": {"data": {"parsed": {"info": {
                        "mint": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
                        "delegate": "Delegate111", "delegatedAmount": {"uiAmountString": "500", "amount": "500000000"},
                        "closeAuthority": "OtherCloser111", "state": "initialized",
                    }}}}}]}
                return {"value": []}
            if method == "getAccountInfo":
                return {"context": {"slot": 480500000}, "value": {"executable": True, "owner": "BPFLoaderUpgradeab1e11111111111111111111111"}}
            raise AssertionError(method)

        view = inspect_view_as(addr, read=fake_rpc, include_positions=False)
        self.assertEqual(view["sol_balance"], 1.5)
        self.assertEqual(len(view["active_delegates"]), 1)
        self.assertEqual(len(view["external_close_authorities"]), 1)

        attr = attribute_address("HYEXCHtHkBagdStcJCp3xbbb9B7sdMdWXFNj6mdsG4hn", read=fake_rpc, include_custom=False)
        self.assertEqual(attr["status"], "published_address_confirmed")
        self.assertEqual(attr["label"]["entity"], "Hylo")

    def test_native_osint_snapshot_net_identity_wallet_feed_and_auto_trace(self):
        with TemporaryDirectory() as tmp:
            store = Path(tmp) / "cases.sqlite3"
            snap_dir = Path(tmp) / "snaps"
            snap = capture_local_snapshot(
                "https://example.org/post",
                store=store, snap_dir=snap_dir,
                fetch_raw=lambda u: (200, u, "text/html", b"<html><head><title>Notice</title></head><body><script>x()</script><p>Paused at 22:29 UTC</p></body></html>"),
            )
            self.assertEqual(snap["title"], "Notice")
            self.assertIn("Paused at 22:29 UTC", snap["excerpt"])
            self.assertNotIn("x()", snap["excerpt"])
            self.assertEqual(len(list_local_snapshots(store=store)["snapshots"]), 1)

        def fake_net_fetch(url, headers=None):
            if "rdap" in url:
                return {"name": "AMAZON-AES", "country": "US", "handle": "NET-1"}
            if "ipinfo" in url:
                return {"org": "AS16509 Amazon.com, Inc.", "country": "US", "city": "Ashburn"}
            if "ensideas" in url:
                return {"address": "0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045", "displayName": "vitalik.eth"}
            return {"Answer": [{"data": "76.76.21.21"}]}

        ip_res = inspect_ip_or_domain("54.1.2.3", fetch_fn=fake_net_fetch)
        self.assertEqual(ip_res["infrastructure_classification"], "datacenter_or_vpn_candidate")
        ens_res = resolve_identity("vitalik.eth", fetch_fn=fake_net_fetch)
        self.assertEqual(ens_res["ethereum_address"], "0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045")

        # Multi-wallet feed classifier + chronological multi-hop auto_trace skipping Jito tips
        w1 = "7FLVBYpdyw8oXjzRSjAGKwfzumE5GjY6y9WM5xqMFoXE"
        w2 = "7uTT8Xi5RWXzy7h9XL244GRgEycDYDhLjr3ZyNdXi8pZ"
        w3 = "F7p3dFrjRTbtRp8FRF6qHLomXbKRBzpvBLjtQcfcgmNe"
        jito = "ADuUkR4vqLUMWXxW9gh6D6L8pMSawimctcNZ5pGwDcEt"

        def fake_history(addr):
            if addr == w1:
                return {"events": [
                    {"signature": "sig1", "slot": 200, "programs": ["99vQwtBwYtrqqD9YSXbdum3KBdxPAVxYTaQ3cfnJSrN2"],
                     "transfers": [
                         {"asset": "SOL", "decimals": 9, "atomic": str(500 * 10**9), "source": w1, "destination": w2},
                         {"asset": "SOL", "decimals": 9, "atomic": str(2 * 10**9), "source": w1, "destination": jito},
                     ]},
                ]}
            if addr == w2:
                return {"events": [
                    {"signature": "sig2", "slot": 210, "programs": ["11111111111111111111111111111111"],
                     "transfers": [{"asset": "SOL", "decimals": 9, "atomic": str(490 * 10**9), "source": w2, "destination": w3}]},
                    {"signature": "sig_old", "slot": 150, "programs": ["11111111111111111111111111111111"],
                     "transfers": [{"asset": "SOL", "decimals": 9, "atomic": str(999 * 10**9), "source": w2, "destination": w1}]},
                ]}
            return {"events": []}

        feed = build_multi_wallet_feed([w1], action_filter="bridge", history_fn=fake_history)
        self.assertEqual(feed["event_count"], 1)
        self.assertEqual(feed["events"][0]["protocol"], "Relay Protocol")

        traced = auto_trace(w1, direction="out", max_hops=2, min_amount=1.0, history_fn=fake_history)
        node_ids = {n["id"] for n in traced["nodes"]}
        self.assertIn(w2, node_ids)
        self.assertIn(w3, node_ids)
        self.assertNotIn(jito, node_ids)
        # Ensure pre-slot-200 edge (slot 150) was excluded by chronological monotonicity!
        self.assertTrue(all(e["slot"] >= 200 for e in traced["edges"]))

        # Verify auto-graph assembly from Anadu's multi-tool observations (auto_trace + bridge + multichain poisoning + Lean proof)
        obs = [
            {"evidence": "E1", "request": {"tool": "auto_trace", "key": w1}, "result": traced},
            {"evidence": "E2", "request": {"tool": "bridge_agg", "key": "4Q8YuFG241guzDtcq96V61Z959guNa68e2MKPCytjeRPQ6sC8Q9D2S7Y63ywKBbaJvEJeqBtZx6oJfzcnnxBcsWw"},
             "result": {"primary_match": {"protocol": "Mayan / Wormhole", "order_id": "SWIFT_1", "trader": w1,
                                          "from_amount": "100", "from_token": "SOL", "to_amount": "4", "to_token": "ETH",
                                          "dest_chain": "ethereum", "dest_address": "0x151355702244245a88d00ae2ce6c9d2d1d6b31ae",
                                          "fulfill_tx": "0x776d"}}},
            {"evidence": "E3", "request": {"tool": "multichain", "key": "0x151355702244245a88d00ae2ce6c9d2d1d6b31ae"},
             "result": {"kind": "address", "chain": "ethereum", "address": "0x151355702244245a88d00ae2ce6c9d2d1d6b31ae",
                        "balance_native": 0.0, "symbol": "ETH",
                        "poisoning_alerts": [{"tx": "0xsp", "spoof_address": "0x076E97cBbb0833cfc0Be4c859cce86860fA6b4A3", "mimics": "0x076E8513"}]}},
            {"verify": {"kind": "signed_sum"}, "proof": {"kind": "signed_sum", "status": "verified", "theorem": "Casebook.sum"}},
        ]
        assembled = assemble_graph_from_observations("Investigate attacker", {"address": w1}, obs)
        node_set = {n["id"] for n in assembled["graph"]["nodes"]}
        self.assertIn("0x151355702244245a88d00ae2ce6c9d2d1d6b31ae", node_set)
        self.assertIn("0x076E97cBbb0833cfc0Be4c859cce86860fA6b4A3", node_set)
        self.assertEqual(len(assembled["graph"]["memos"]), 1)
        self.assertEqual(len(assembled["items"]), 3)

    def test_anadu_evm_attribution_and_shorthand_tool_json_guard(self):
        from anadu_study import converse, parse_decision, read_tool

        tx_hash = "0x05a963615630b65ef9433d775a0dc6c1304b70fccd3ab599f493c62733c7bfe7"
        vitalik = "0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045"

        # Shorthand {"trace": "0x..."} normalizes cleanly into a standard tool call
        parsed = parse_decision(f'{{"trace":"{tx_hash}"}}')
        self.assertEqual(parsed, {"tool": "trace", "key": tx_hash})

        # attribution accepts 0x EVM addresses instead of failing Solana base58 validation
        attr = read_tool({"tool": "attribution", "key": vitalik}, {}, {})
        self.assertEqual(attr["address"], vitalik)
        self.assertEqual(attr["chain"], "ethereum")

        # converse() executes shorthand tool JSON and never leaks raw JSON as final prose
        turns = iter([
            f'{{"trace":"{tx_hash}"}}',
            '{"raw_json_not_prose": true}',
            "Decoded Ethereum transfer cleanly [E1].",
        ])
        calls = []

        def fake_reader(req, profiles, traces):
            calls.append(req)
            return {"chain": "ethereum", "kind": "tx", "hash": req["key"]}

        out = converse("Inspect tx", lambda _msgs: next(turns), reader=fake_reader)
        self.assertEqual(out["status"], "answered")
        self.assertEqual(calls, [{"tool": "trace", "key": tx_hash}])
        self.assertEqual(out["answer"], "Decoded Ethereum transfer cleanly [E1].")


if __name__ == "__main__":
    unittest.main()
