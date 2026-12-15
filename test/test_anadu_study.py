from contextlib import redirect_stderr
from hashlib import sha256
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from anadu_study import converse, main, study, verify_live_claim
from test_programs import PROGRAM, ProgramRpc
from train_qwen4 import BASE


class AnaduStudyTests(unittest.TestCase):
    def test_live_tool_bridge_requires_an_observed_citation(self):
        actions = iter((
            {"answer": "Premature conclusion.", "evidence": ["E9"]},
            {"tool": "program", "key": PROGRAM, "instruction": "deposit"},
            {"answer": "The published interface has a deposit instruction.", "evidence": ["E1"]},
        ))
        prompts = []

        def generate(messages):
            prompts.append(messages[-1]["content"])
            return json.dumps(next(actions))

        with TemporaryDirectory() as root, patch.dict("os.environ", {"CASEBOOK_PROGRAM_STORE": str(Path(root) / "test.sqlite")}), \
                patch("programs.rpc", ProgramRpc()), patch("anadu_study.read_build_registry", return_value={"is_verified": False}):
            result = study("Read the published program interface.", {"program": PROGRAM}, generate)
        self.assertEqual(result["status"], "answered")
        self.assertIn("successful reads", prompts[1])
        self.assertIn('"name":"deposit"', prompts[2])
        self.assertEqual(result["evidence"], ["E1"])
        self.assertEqual(result["observations"][0]["result"]["instruction"]["name"], "deposit")

    def test_study_discovers_source_files_at_the_verified_commit(self):
        commit = "8867f751c0f69367ba03af4f85510b5611989491"
        repo = "solana-program/stake-pool"
        program = ProgramRpc()
        digest = sha256(program.code).hexdigest()
        verified = {"is_verified": True, "repo_url": "https://github.com/" + repo, "commit": commit,
                    "executable_hash": digest, "on_chain_hash": digest}
        responses = {
            f"https://api.github.com/repos/{repo}/contents/?ref={commit}":
                b'[{"name":"program","type":"dir"}]',
            f"https://api.github.com/repos/{repo}/contents/program?ref={commit}":
                b'[{"name":"processor.rs","type":"file"}]',
            f"https://raw.githubusercontent.com/{repo}/{commit}/program/processor.rs": b"pub fn process_deposit() {}\n",
        }
        decisions = iter((
            {"tool": "source", "key": PROGRAM},
            {"tool": "source", "key": PROGRAM, "path": "program/"},
            {"tool": "source", "key": PROGRAM, "path": "program/processor.rs"},
            {"answer": "The verified source declares a deposit handler.", "evidence": ["E3"]},
        ))

        def fetch(request, *, timeout):
            return BytesIO(responses.pop(request.full_url))

        with TemporaryDirectory() as root, patch.dict("os.environ", {"CASEBOOK_PROGRAM_STORE": str(Path(root) / "test.sqlite")}), \
                patch("programs.rpc", program), patch("anadu_study.read_build_registry", return_value=verified), \
                patch("anadu_study.urlopen", side_effect=fetch):
            result = study("Find the handler's source.", {"program": PROGRAM}, lambda _: json.dumps(next(decisions)))
        self.assertEqual(result["status"], "answered")
        first, second, third = (row["result"] for row in result["observations"])
        self.assertEqual(first["entries"]["items"], [{"path": "program/", "type": "dir"}])
        self.assertEqual(second["entries"]["items"], [{"path": "program/processor.rs", "type": "file"}])
        self.assertEqual(third["commit"], commit)
        self.assertEqual(third["text"], "pub fn process_deposit() {}\n")
        self.assertFalse(responses)

    def test_cli_rejects_a_checkpoint_from_another_revision_before_loading_cuda(self):
        with TemporaryDirectory() as root:
            folder = Path(root)
            (folder / "casebook-run.json").write_text(json.dumps({
                "base": BASE, "base_revision": "0" * 40, "trained_sha256": "a" * 64,
            }), encoding="utf-8")
            arguments = ["anadu_study.py", "--adapter", root, "--program", PROGRAM, "Study program."]
            stderr = StringIO()
            with patch.object(sys, "argv", arguments), patch("train_qwen4.gpu_model") as load, redirect_stderr(stderr):
                with self.assertRaises(SystemExit):
                    main()
            load.assert_not_called()
            self.assertIn("different base_revision", stderr.getvalue())

    def test_account_tool_and_live_lean_verification_work_in_study(self):
        import os
        import shutil
        from anadu_live_curriculum import build_live_demonstrations, verify_disjoint_from_live_benchmark
        from anadu_study import read_tool

        fake_account = {
            "context": {"slot": 480000001},
            "value": {
                "owner": "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
                "executable": False,
                "lamports": 1461600,
                "space": 82,
                "data": {"parsed": {"type": "mint", "info": {"decimals": 6}}},
            },
        }
        with patch("anadu_study.rpc", return_value=fake_account):
            info = read_tool({"tool": "account", "key": PROGRAM}, {}, {})
        self.assertTrue(info["exists"])
        self.assertEqual(info["parsed"]["info"]["decimals"], 6)

        if shutil.which(os.environ.get("CASEBOOK_LEAN") or "lean"):
            rows, keys = build_live_demonstrations(per_family=1)
            verify_disjoint_from_live_benchmark(keys)
            self.assertEqual(len(rows), 30)

    @unittest.skipUnless(shutil.which(os.environ.get("CASEBOOK_LEAN") or "lean"), "Lean 4 is unavailable")
    def test_verify_live_claim_supports_native_balance_and_evm_tx_checks(self):
        sol_sig = "5rDXC5sZ974hJ7cjg8LCLbKUk8GCc6u2HQi1NamUZijLdFKxLWZk7DYgcnH1PUT21ffJsfgBCYKHnZKaDLUHf4qr"
        tx1 = "0x" + "1" * 64
        tx2 = "0x" + "2" * 64
        wbtc = "0x2260fac5e5542a773aa44fbcfedf7c193bc2c599"
        sender = "0x" + "a" * 40
        recipient = "0x" + "b" * 40
        traces = {
            sol_sig: {"signature": sol_sig, "slot": 480000010, "success": True,
                      "balance_totals": {"opening": 1000000, "closing": 995000, "fee": 5000}},
            tx1: {
                "chain": "ethereum", "kind": "tx", "hash": tx1, "block": 26617463, "status": "ok",
                "from": sender, "to": wbtc, "value_wei": "0",
                "token_transfers": [{"from": sender, "to": recipient, "token": "WBTC",
                                     "token_address": wbtc, "amount_atomic": "1270192571"}],
            },
            tx2: {
                "chain": "ethereum", "kind": "tx", "hash": tx2, "block": 26617480, "status": "ok",
                "from": recipient, "to": sender, "value_wei": "1500000000000000000", "token_transfers": [],
            },
        }
        nat = verify_live_claim({"kind": "native_balance", "signature": sol_sig}, traces)
        self.assertEqual(nat["status"], "verified")
        self.assertEqual(nat["checker"], "Lean 4")

        erc20 = verify_live_claim({"kind": "balance_delta", "signature": tx1, "account": recipient.upper(),
                                   "mint": wbtc, "value": 1270192571}, traces)
        self.assertEqual(erc20["status"], "verified")
        self.assertEqual(erc20["checker"], "Lean 4")

        eth_chk = verify_live_claim({"kind": "balance_delta", "signature": tx2, "account": recipient,
                                     "mint": "ETH", "value": -1500000000000000000}, traces)
        self.assertEqual(eth_chk["status"], "verified")

        chron_ok = verify_live_claim({"kind": "funding_order", "source": tx1, "target": tx2}, traces)
        self.assertEqual(chron_ok["status"], "unresolved")
        self.assertEqual(chron_ok["source_block"], 26617463)
        self.assertEqual(chron_ok["target_block"], 26617480)

        chron_bad = verify_live_claim({"kind": "funding_order", "source": tx2, "target": tx1}, traces)
        self.assertEqual(chron_bad["status"], "contradicted")

    @unittest.skipUnless(shutil.which(os.environ.get("CASEBOOK_LEAN") or "lean"), "Lean 4 is unavailable")
    def test_converse_runs_lean_checks_on_every_evidentiary_turn(self):
        tx1 = "0x" + "c" * 64
        tx2 = "0x" + "d" * 64
        wbtc = "0x2260fac5e5542a773aa44fbcfedf7c193bc2c599"
        a1, a2, a3 = "0x" + "1" * 40, "0x" + "2" * 40, "0x" + "3" * 40
        fixtures = {
            tx1: {"chain": "ethereum", "kind": "tx", "hash": tx1, "block": 26617463, "status": "ok",
                  "token_transfers": [{"from": a1, "to": a2, "token": "WBTC", "token_address": wbtc, "amount_atomic": "1000"}]},
            tx2: {"chain": "ethereum", "kind": "tx", "hash": tx2, "block": 26617490, "status": "ok",
                  "token_transfers": [
                      {"from": a2, "to": a3, "token": "WBTC", "token_address": wbtc, "amount_atomic": "400"},
                      {"from": a2, "to": a1, "token": "WBTC", "token_address": wbtc, "amount_atomic": "600"},
                  ]},
        }

        def fake_reader(req, profiles, traces):
            res = fixtures[req["key"]]
            traces[req["key"]] = res
            return res

        prompts = []
        replies = iter((
            json.dumps({"tool": "multichain", "key": tx1, "chain": "ethereum"}),
            json.dumps({"tool": "multichain", "key": tx2, "chain": "ethereum"}),
            json.dumps({"verify": {"kind": "balance_delta", "signature": tx1, "account": a2, "mint": wbtc, "value": 1000}}),
            "Verified both transfers in Lean 4 [E1][E2].",
        ))

        def fake_gen(messages):
            prompts.append(messages[-1]["content"])
            return next(replies)

        events = []
        res = converse("Check both txs.", fake_gen, reader=fake_reader, on_event=events.append)
        self.assertEqual(res["status"], "answered")
        self.assertIn('"lean_checks"', prompts[1])
        self.assertIn('"lean_checks"', prompts[2])
        proof_events = [e for e in events if e.get("type") == "proof"]
        self.assertGreaterEqual(len(proof_events), 3)
        self.assertTrue(any(e["proof"].get("kind") == "balance_delta" and e["proof"]["status"] == "verified" for e in proof_events))
