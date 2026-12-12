from contextlib import redirect_stderr
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from anadu_study import main, study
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
            self.assertEqual(len(rows), 11)
