import base64
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zlib

from solders.pubkey import Pubkey


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from programs import inspect_program, watch_program


PROGRAM = "SPoo1Ku8WFXoNDMHPsrGSTSG1Y47rzgn41SLUNakuHy"
PROGRAM_DATA = "EmiU8AQkB2sswTxVB6aCmsAJftoowZGGDXuytm6X65R3"
UPGRADEABLE_LOADER = "BPFLoaderUpgradeab1e11111111111111111111111"
AUTHORITY = "11111111111111111111111111111111"


def account(owner, executable, data):
    return {"owner": owner, "executable": executable, "space": len(data),
            "data": [base64.b64encode(data).decode(), "base64"]}


class ProgramRpc:
    slot = 85
    deployment = 80
    code = b"\x7fELF-program-v1"
    interface_name = "deposit"

    def __call__(self, method, parameters):
        pubkey = Pubkey.from_string(PROGRAM)
        idl_address = str(Pubkey.create_with_seed(Pubkey.find_program_address([], pubkey)[0], "anchor:idl", pubkey))
        interface = {"address": PROGRAM, "instructions": [{"name": self.interface_name, "discriminator": [17]}]}
        compressed = zlib.compress(json.dumps(interface).encode())
        idl = (sha256(b"internal:IdlAccount").digest()[:8] + bytes(Pubkey.from_string(AUTHORITY))
               + len(compressed).to_bytes(4, "little") + compressed)
        program = account(UPGRADEABLE_LOADER, True, b"\x02\0\0\0" + bytes(Pubkey.from_string(PROGRAM_DATA)))
        deployed = account(UPGRADEABLE_LOADER, False, b"\x03\0\0\0" + self.deployment.to_bytes(8, "little")
                           + b"\x01" + bytes(Pubkey.from_string(AUTHORITY)) + self.code)
        data = {PROGRAM: program, PROGRAM_DATA: deployed, idl_address: account(PROGRAM, False, idl)}
        addresses, options = parameters
        if options["commitment"] != "finalized":
            raise AssertionError("Program evidence must be finalized.")
        if method == "getAccountInfo":
            value = data[addresses]
        elif method == "getMultipleAccounts":
            value = [data.get(address) for address in addresses]
        else:
            raise AssertionError(f"Unexpected RPC method {method}.")
        return {"context": {"slot": self.slot}, "value": value}


class ProgramStudyTests(unittest.TestCase):
    def test_deployment_change_keeps_old_interface_quarantined_until_source_changes(self):
        rpc = ProgramRpc()
        with TemporaryDirectory() as temp:
            store = Path(temp) / "programs.sqlite"
            first = inspect_program(PROGRAM, read=rpc, store=store)
            self.assertEqual(first["deployment"]["slot"], 80)
            self.assertEqual(first["deployment"]["programdata"], PROGRAM_DATA)
            self.assertEqual(first["deployment"]["code_sha256"], sha256(b"\x7fELF-program-v1").hexdigest())
            self.assertEqual(first["interface"]["status"], "published")
            self.assertEqual(first["interface"]["definition"]["instructions"][0]["name"], "deposit")

            rpc.code, rpc.deployment, rpc.slot = b"\x7fELF-program-v2", 90, 92
            upgraded = inspect_program(PROGRAM, read=rpc, store=store)
            self.assertEqual(upgraded["revision"], "deployment_changed")
            self.assertEqual(upgraded["interface"]["status"], "needs_review")
            self.assertEqual(inspect_program(PROGRAM, read=rpc, store=store)["interface"]["status"], "needs_review")

            rpc.interface_name, rpc.slot = "deposit_v2", 94
            updated = inspect_program(PROGRAM, read=rpc, store=store)
            self.assertEqual(updated["revision"], "interface_changed")
            self.assertEqual(updated["interface"]["status"], "published")
            self.assertEqual([entry["deployment"]["slot"] for entry in updated["history"]], [80, 90, 90])

    def test_an_older_interface_still_requires_review_after_multiple_upgrades(self):
        rpc = ProgramRpc()
        with TemporaryDirectory() as temp:
            store = Path(temp) / "programs.sqlite"
            first = inspect_program(PROGRAM, read=rpc, store=store)
            rpc.code, rpc.deployment, rpc.slot, rpc.interface_name = b"\x7fELF-v2", 90, 92, "deposit_v2"
            middle = inspect_program(PROGRAM, read=rpc, store=store)
            self.assertEqual(middle["interface"]["status"], "published")

            rpc.code, rpc.deployment, rpc.slot, rpc.interface_name = b"\x7fELF-v3", 100, 102, "deposit"
            latest = inspect_program(PROGRAM, read=rpc, store=store)
            self.assertEqual(latest["interface"]["sha256"], first["interface"]["sha256"])
            self.assertEqual(latest["interface"]["status"], "needs_review")

    def test_watch_reports_an_upgrade_after_a_provider_error(self):
        fixture = ProgramRpc()
        polling = iter(("first", "unavailable", "unchanged", "upgraded"))

        def read(method, params):
            if method == "getAccountInfo":
                state = next(polling)
                if state == "unavailable":
                    raise TimeoutError("RPC timed out.")
                if state == "upgraded":
                    fixture.code, fixture.deployment, fixture.slot = b"\x7fELF-v2", 90, 92
            return fixture(method, params)

        with TemporaryDirectory() as temp, patch.dict("os.environ", {"CASEBOOK_PROGRAM_STORE": str(Path(temp) / "programs.sqlite")}), \
                patch("programs.rpc", side_effect=read), patch("programs.sleep"), \
                patch("programs.read_build_registry", return_value={"is_verified": False}):
            events = watch_program(PROGRAM, 60)
            first, unavailable, resumed, changed = (next(events) for _ in range(4))
        self.assertEqual([row["event"] for row in (first, unavailable, resumed, changed)],
                         ["observed", "unavailable", "resumed", "changed"])
        self.assertEqual(changed["deployment"]["slot"], 90)
        self.assertEqual(changed["interface"]["status"], "needs_review")

    def test_verified_source_is_bound_to_current_executable_bytes(self):
        rpc = ProgramRpc()
        rpc.code = b"\x7fELF-source-match\0\0"
        digest = sha256(b"\x7fELF-source-match").hexdigest()
        commit = "8867f751c0f69367ba03af4f85510b5611989491"
        published = {"is_verified": True, "on_chain_hash": digest, "executable_hash": digest, "commit": commit,
                     "repo_url": "https://github.com/solana-program/stake-pool"}
        with TemporaryDirectory() as temp:
            store = Path(temp) / "programs.sqlite"
            first = inspect_program(PROGRAM, read=rpc, store=store, source_lookup=lambda _: published)
            self.assertEqual(first["verified_source"]["status"], "verified")
            self.assertTrue(first["verified_source"]["pinned_source"].endswith(commit))
            rpc.slot, rpc.deployment, rpc.code = 92, 90, b"\x7fELF-unverified-new-version"
            next_version = inspect_program(PROGRAM, read=rpc, store=store, source_lookup=lambda _: published)
            self.assertEqual(next_version["verified_source"]["status"], "deployment_mismatch")
            self.assertNotIn("pinned_source", next_version["verified_source"])

    def test_loader_v4_finalization_exposes_next_version_as_a_distinct_role(self):
        loader = "LoaderV411111111111111111111111111111111111"
        code = b"\x7fELF-v4"
        exact = (80).to_bytes(8, "little") + bytes(Pubkey.from_string(PROGRAM_DATA)) + (2).to_bytes(8, "little") + code
        deployed = account(loader, True, exact)

        def read(method, _):
            value = deployed if method == "getAccountInfo" else [deployed, None]
            return {"context": {"slot": 90}, "value": value}

        with TemporaryDirectory() as temp:
            profile = inspect_program(PROGRAM, read=read, store=Path(temp) / "programs.sqlite")
        self.assertEqual(profile["deployment"]["state"], "finalized")
        self.assertEqual(profile["deployment"]["next_version"], PROGRAM_DATA)
        self.assertIsNone(profile["deployment"]["upgrade_authority"])
        self.assertEqual(profile["deployment"]["code_sha256"], sha256(code).hexdigest())
