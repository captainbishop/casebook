import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from anadu_chat import extract_seed, investigate
from anadu_study import read_tool
from incident_intake import discover_protocol, extract_image_leads, fetch_social_post, parse_text_leads
from wallet import wallet_history_window


SAMPLE_PROG = "1avaAUcjccXCjSZzwUvB2gS3DzkkieV2Mw8CjdN65uu"
SAMPLE_SIG = "5rDXC5sZ974hJ7cjg8LCLbKUk8GCc6u2HQi1NamUZijLdFKxLWZk7DYgcnH1PUT21ffJsfgBCYKHnZKaDLUHf4qr"


class IncidentIntakeTests(unittest.TestCase):
    def test_parse_text_leads_extracts_handles_utc_window_and_protocol(self):
        text = (
            "Lavarage @Lavaragexyz · 7h\n"
            "At 21:12 UTC on Dec 14, the lending portion of our SOL and USDC staking pools was exploited.\n"
            "Investigating with @asymmetric_re. https://lavarage.xyz/status"
        )
        leads = parse_text_leads(text, reference_year=2026)
        self.assertEqual(leads["handles"], ["@Lavaragexyz", "@asymmetric_re"])
        self.assertEqual(leads["around_utc_guess"], "2026-12-14T21:12:00Z")
        self.assertIn("Lavarage", leads["candidate_protocols"])
        self.assertIn("https://lavarage.xyz/status", leads["urls"])

    def test_extract_image_leads_validates_format_and_hashes(self):
        with self.assertRaises(ValueError):
            extract_image_leads(b"not-an-image", "bad.txt")
        fake_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
        out = extract_image_leads(
            fake_png, "tweet.png",
            ocr_fn=lambda _b, _ext: "Lavarage @Lavaragexyz\nAt 21:12 UTC on Dec 14, pool drained.",
        )
        self.assertEqual(out["format"], "png")
        self.assertEqual(out["ocr_status"], "ok")
        self.assertEqual(out["corroboration_status"], "unverified_screenshot_ocr")
        self.assertEqual(len(out["image_sha256"]), 64)
        self.assertEqual(out["leads"]["around_utc_guess"], "2026-12-14T21:12:00Z")

    def test_fetch_social_post_uses_fxtwitter_or_syndication_fallback(self):
        url = "https://x.com/Lavaragexyz/status/1868123456789012345"

        def mock_json(endpoint):
            if "fxtwitter" in endpoint:
                raise RuntimeError("rate limited")
            if "syndication" in endpoint:
                return {
                    "text": "At 21:12 UTC on Dec 14 pools drained.",
                    "created_at": "Mon Dec 15 04:10:00 +0000 2026",
                    "user": {"name": "Lavarage", "screen_name": "Lavaragexyz"},
                }
            raise AssertionError(endpoint)

        post = fetch_social_post(url, fetch_json=mock_json)
        self.assertEqual(post["source_endpoint"], "syndication")
        self.assertEqual(post["handle"], "@Lavaragexyz")
        self.assertEqual(post["corroboration_status"], "unverified_social_post")
        self.assertEqual(post["leads"]["around_utc_guess"], "2026-12-14T21:12:00Z")

    def test_discover_protocol_filters_boilerplate_and_extracts_candidates(self):
        def mock_json(url):
            if url == "https://api.llama.fi/protocols":
                return [{
                    "name": "Lavarage", "slug": "lavarage", "twitter": "Lavaragexyz",
                    "chains": ["Solana"], "url": "https://lavarage.xyz", "tvl": 120000,
                }]
            if url == "https://api.llama.fi/protocol/lavarage":
                return {
                    "name": "Lavarage", "slug": "lavarage", "twitter": "Lavaragexyz",
                    "chains": ["Solana"], "url": "https://lavarage.xyz", "module": "lavarage/index.js",
                    "tvl": [{"date": 1797292800, "totalLiquidityUSD": 56551}],
                }
            if "api.github.com/search/repositories" in url:
                return {"items": [{"full_name": "example/lavarage-sdk", "html_url": "https://github.com/example/lavarage-sdk", "default_branch": "main", "stargazers_count": 5}]}
            raise AssertionError(url)

        def mock_text(url):
            if "lavarage/index.js" in url:
                # Include both real candidate and Tokenkeg boilerplate (which must be filtered out)
                return f'const PROGRAM = "{SAMPLE_PROG}"; const TOK = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA";'
            return ""

        res = discover_protocol("@Lavaragexyz", fetch_json=mock_json, fetch_text=mock_text)
        addrs = [row["address"] for row in res["candidate_solana_addresses"]]
        self.assertIn(SAMPLE_PROG, addrs)
        self.assertNotIn("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA", addrs)
        self.assertEqual(res["official_urls"], ["https://lavarage.xyz"])
        self.assertEqual(res["corroboration_status"], "offchain_candidate_requires_onchain_verification")

    def test_wallet_history_window_stops_at_target_utc_range(self):
        pages = [
            [
                {"signature": "S" * 88, "slot": 490000050, "blockTime": 1797295000, "err": None},
                {"signature": SAMPLE_SIG, "slot": 490000000, "blockTime": 1797282720, "err": None},  # 2026-12-14T21:12:00Z
                {"signature": "T" * 88, "slot": 489990000, "blockTime": 1797200000, "err": None},
            ]
        ]

        def mock_rpc(method, params):
            self.assertEqual(method, "getSignaturesForAddress")
            return pages[0]

        win = wallet_history_window(SAMPLE_PROG, "2026-12-14T21:12:00Z", window_minutes=60, read=mock_rpc)
        self.assertTrue(win["reached_window"])
        self.assertEqual(win["match_count"], 1)
        self.assertEqual(win["matches"][0]["signature"], SAMPLE_SIG)
        self.assertEqual(win["matches"][0]["delta_seconds"], 0)

    def test_read_tool_and_investigate_accept_social_and_image_intake(self):
        seed = extract_seed("Check https://x.com/Lavaragexyz/status/1868123456789012345")
        self.assertEqual(seed["social_url"], "https://x.com/Lavaragexyz/status/1868123456789012345")

        captured = {}
        fake_leads = {
            "image_sha256": "a" * 64,
            "ocr_status": "ok",
            "ocr_text": "Lavarage @Lavaragexyz At 21:12 UTC on Dec 14 exploited.",
            "leads": {"candidate_protocols": ["Lavarage"], "handles": ["@Lavaragexyz"], "around_utc_guess": "2026-12-14T21:12:00Z"},
        }

        def fake_converse(q, gen, seed=None, **_kwargs):
            captured["q"] = q
            captured["seed"] = seed
            return {"status": "answered", "answer": "Discovered and verified.", "evidence": ["E1"], "observations": [], "thoughts": []}

        with patch.dict(os.environ, {"ANADU_API_URL": "https://mock.local"}), \
             patch("anadu_chat.remote_stream_generator", return_value=lambda _m, _cb=None: "ok"), \
             patch("anadu_chat.converse", side_effect=fake_converse):
            out = investigate("Trace this screenshot.", image_leads=fake_leads)
        self.assertEqual(out["status"], "answered")
        self.assertIn("Lavarage", captured["q"])
        self.assertEqual(captured["seed"]["around_utc"], "2026-12-14T21:12:00Z")
        self.assertEqual(captured["seed"]["protocol_query"], "Lavarage")

        with patch("anadu_study.discover_protocol", return_value={"query": "Lavarage", "matches": []}):
            res = read_tool({"tool": "protocol_discovery", "key": "Lavarage"}, {}, {})
        self.assertEqual(res["query"], "Lavarage")


if __name__ == "__main__":
    unittest.main()
