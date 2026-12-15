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
from incident_intake import discover_protocol, extract_document_leads, extract_image_leads, fetch_social_post, parse_text_leads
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

    def test_extract_document_leads_multi_format(self):
        import io
        import json
        import zipfile

        # 1. CSV export with Solana address & UTC time
        csv_bytes = f"time,wallet,amount\n2026-12-14T21:12:00Z,{SAMPLE_PROG},125.5\n".encode("utf-8")
        c_res = extract_document_leads(csv_bytes, filename="transfers.csv")
        self.assertEqual(c_res["format"], "csv")
        self.assertIn(SAMPLE_PROG, c_res["leads"]["solana_addresses"])

        # 2. HTML saved explorer page
        html_bytes = f"<html><body><script>ignore</script><p>Drainer {SAMPLE_PROG} tx {SAMPLE_SIG}</p></body></html>".encode("utf-8")
        h_res = extract_document_leads(html_bytes, filename="page.html")
        self.assertIn(SAMPLE_PROG, h_res["leads"]["solana_addresses"])
        self.assertIn(SAMPLE_SIG, h_res["leads"]["solana_signatures"])

        # 3. DOCX archive
        docx_buf = io.BytesIO()
        with zipfile.ZipFile(docx_buf, "w") as zf:
            zf.writestr(
                "word/document.xml",
                f'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Incident brief for {SAMPLE_PROG}</w:t></w:r></w:p></w:body></w:document>',
            )
        d_res = extract_document_leads(docx_buf.getvalue(), filename="brief.docx")
        self.assertEqual(d_res["format"], "docx")
        self.assertIn(SAMPLE_PROG, d_res["leads"]["solana_addresses"])

        # 4. XLSX archive
        xlsx_buf = io.BytesIO()
        with zipfile.ZipFile(xlsx_buf, "w") as zf:
            zf.writestr("xl/sharedStrings.xml", f'<sst><si><t>{SAMPLE_PROG}</t></si></sst>')
            zf.writestr("xl/worksheets/sheet1.xml", '<worksheet><sheetData><row><c t="s"><v>0</v></c></row></sheetData></worksheet>')
        x_res = extract_document_leads(xlsx_buf.getvalue(), filename="ledger.xlsx")
        self.assertEqual(x_res["format"], "xlsx")
        self.assertIn(SAMPLE_PROG, x_res["leads"]["solana_addresses"])

        # 5. Minimal PDF with literal text
        pdf_bytes = f"%PDF-1.4\n1 0 obj\n<< /Length 64 >>\nstream\nBT ({SAMPLE_PROG}) Tj ET\nendstream\nendobj\n%%EOF".encode("latin-1")
        p_res = extract_document_leads(pdf_bytes, filename="report.pdf")
        self.assertEqual(p_res["format"], "pdf")
        self.assertIn(SAMPLE_PROG, p_res["leads"]["solana_addresses"])

        # 6. Obsidian JSON Canvas v1.0
        canvas_bytes = json.dumps({
            "nodes": [{"id": SAMPLE_PROG, "text": "Drainer"}],
            "edges": [],
        }).encode("utf-8")
        cv_res = extract_document_leads(canvas_bytes, filename="trace.canvas")
        self.assertEqual(len(cv_res["graph"]["nodes"]), 1)
        self.assertEqual(cv_res["graph"]["nodes"][0]["id"], SAMPLE_PROG)

    def test_clustering_time_budget_returns_partial_cleanly(self):
        import time
        from clustering import analyze_cluster

        def slow_hist(_addr):
            time.sleep(0.05)
            return {"events": []}

        def slow_prog(_addr):
            time.sleep(0.05)
            return {"deployment": {}}

        def slow_fund(_addr):
            time.sleep(0.05)
            return {"edges": []}

        # With tight budget and 2 subjects, still returns clean schema without throwing
        res = analyze_cluster(
            [SAMPLE_PROG, "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4"],
            time_budget_s=2.0,
            history_fn=slow_hist,
            program_fn=slow_prog,
            funding_fn=slow_fund,
        )
        self.assertIn("partial", res)
        self.assertIn("scanned_subjects", res)
        self.assertGreaterEqual(res["scanned_subjects"], 1)


if __name__ == "__main__":
    unittest.main()
