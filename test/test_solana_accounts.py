import base64
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
import unittest
import zlib

from solders.pubkey import Pubkey


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from programs import IDL_DISCRIMINATOR, UPGRADEABLE_LOADER, inspect_program
from solana_accounts import inspect_account
from solana_idl import account_discriminator, decode_account, diff_interfaces, interface_summary


PROGRAM = str(Pubkey.from_bytes(bytes([42] * 32)))
PDA = str(Pubkey.from_bytes(bytes([7] * 32)))
AUTHORITY_A = str(Pubkey.from_bytes(bytes([9] * 32)))
AUTHORITY_B = str(Pubkey.from_bytes(bytes([10] * 32)))
MINT = str(Pubkey.from_bytes(bytes([11] * 32)))
TOKEN_2022 = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"


class AccountAndUpgradeDiffTests(unittest.TestCase):
    def test_decode_anchor_v030_account_with_trailing_padding(self):
        idl = {
            "accounts": [{"name": "PoolState", "discriminator": [1, 2, 3, 4, 5, 6, 7, 8]}],
            "types": [{
                "name": "PoolState",
                "type": {
                    "kind": "struct",
                    "fields": [
                        {"name": "authority", "type": "pubkey"},
                        {"name": "fee_bps", "type": "u16"},
                        {"name": "reserve", "type": "u64"},
                        {"name": "paused", "type": "bool"},
                    ],
                },
            }],
        }
        raw = (
            bytes([1, 2, 3, 4, 5, 6, 7, 8])
            + bytes(Pubkey.from_string(AUTHORITY_A))
            + struct.pack("<HQ?", 30, 123_456_789_000, False)
            + b"\x00" * 16
        )
        decoded = decode_account(raw, {"definition": idl, "source": "test", "sha256": "a" * 64, "binding": "unverified"})
        self.assertEqual(decoded["status"], "decoded")
        self.assertEqual(decoded["account"], "PoolState")
        self.assertEqual(decoded["fields"]["authority"], AUTHORITY_A)
        self.assertEqual(decoded["fields"]["fee_bps"], 30)
        self.assertEqual(decoded["fields"]["reserve"], "123456789000")
        self.assertIs(decoded["fields"]["paused"], False)
        self.assertEqual(decoded["trailing_bytes"], 16)

    def test_decode_anchor_legacy_account_derives_pascal_case_discriminator(self):
        idl = {
            "accounts": [{
                "name": "VaultConfig",
                "type": {"kind": "struct", "fields": [{"name": "cap", "type": "u32"}]},
            }],
        }
        prefix = sha256(b"account:VaultConfig").digest()[:8]
        self.assertEqual(account_discriminator(idl["accounts"][0]), prefix)
        decoded = decode_account(prefix + struct.pack("<I", 999), {"definition": idl, "source": "test", "sha256": "b" * 64, "binding": "unverified"})
        self.assertEqual(decoded["fields"], {"cap": 999})
        self.assertEqual(decoded["trailing_bytes"], 0)

    def test_inspect_account_decodes_token_2022_extensions(self):
        def fake_rpc(method, params):
            self.assertEqual(method, "getAccountInfo")
            encoding = params[1]["encoding"]
            if encoding == "base64":
                return {"context": {"slot": 480000100}, "value": {
                    "owner": TOKEN_2022, "executable": False, "lamports": 2_500_000,
                    "data": [base64.b64encode(b"\x01" * 170).decode(), "base64"],
                }}
            return {"context": {"slot": 480000100}, "value": {
                "owner": TOKEN_2022, "executable": False, "lamports": 2_500_000,
                "data": {"parsed": {
                    "type": "mint",
                    "info": {
                        "decimals": 6, "supply": "1000000000", "isInitialized": True,
                        "mintAuthority": AUTHORITY_A, "freezeAuthority": None,
                        "extensions": [
                            {"extension": "transferFeeConfig", "state": {"newerTransferFee": {"transferFeeBasisPoints": 300}}},
                            {"extension": "permanentDelegate", "state": {"delegate": AUTHORITY_B}},
                        ],
                    },
                }},
            }}

        info = inspect_account(MINT, read=fake_rpc)
        self.assertTrue(info["exists"])
        self.assertEqual(info["builtin"]["kind"], "token_mint")
        self.assertEqual(info["builtin"]["decimals"], 6)
        self.assertEqual([e["extension"] for e in info["builtin"]["extensions"]], ["transferFeeConfig", "permanentDelegate"])

    def test_interface_and_program_upgrade_diff_tracks_binary_authority_and_idl_changes(self):
        idl_v1 = {
            "instructions": [
                {"name": "swap", "accounts": [{"name": "pool"}, {"name": "user"}], "args": [{"name": "amount", "type": "u64"}]},
                {"name": "legacy_init", "accounts": [{"name": "admin"}], "args": []},
            ],
            "accounts": [{"name": "Pool"}],
        }
        idl_v2 = {
            "instructions": [
                {"name": "swap", "accounts": [{"name": "pool"}, {"name": "user"}, {"name": "fee_vault"}], "args": [{"name": "amount", "type": "u64"}, {"name": "min_out", "type": "u64"}]},
                {"name": "pause_pool", "accounts": [{"name": "admin"}], "args": []},
            ],
            "accounts": [{"name": "Pool"}, {"name": "FeeVault"}],
        }
        diff = diff_interfaces(interface_summary(idl_v1), interface_summary(idl_v2))
        self.assertEqual(diff["added_instructions"], ["pause_pool"])
        self.assertEqual(diff["removed_instructions"], ["legacy_init"])
        self.assertEqual(diff["added_accounts"], ["FeeVault"])
        self.assertEqual(len(diff["changed_instructions"]), 1)
        self.assertEqual(diff["changed_instructions"][0]["added_accounts"], ["fee_vault"])
        self.assertTrue(diff["changed_instructions"][0]["args_changed"])

        # End-to-end SQLite program observation upgrade diff
        prog_pubkey = Pubkey.from_string(PROGRAM)
        base_pda, _ = Pubkey.find_program_address([], prog_pubkey)
        idl_addr = str(Pubkey.create_with_seed(base_pda, "anchor:idl", prog_pubkey))
        progdata_addr = str(Pubkey.from_bytes(bytes([55] * 32)))
        state = {"slot": 400_000_000, "dep_slot": 399_000_000, "auth": AUTHORITY_A, "code": b"v1-binary", "idl": idl_v1}

        def pack_idl(doc):
            comp = zlib.compress(json.dumps(doc).encode())
            return IDL_DISCRIMINATOR + bytes(32) + len(comp).to_bytes(4, "little") + comp

        def fake_rpc(method, params):
            prog_acct = {
                "owner": UPGRADEABLE_LOADER, "executable": True,
                "data": [base64.b64encode(b"\x02\0\0\0" + bytes(Pubkey.from_string(progdata_addr))).decode(), "base64"],
            }
            pd_bytes = b"\x03\0\0\0" + state["dep_slot"].to_bytes(8, "little") + b"\x01" + bytes(Pubkey.from_string(state["auth"])) + state["code"]
            pd_acct = {"owner": UPGRADEABLE_LOADER, "executable": False, "data": [base64.b64encode(pd_bytes).decode(), "base64"]}
            idl_acct = {"owner": PROGRAM, "executable": False, "data": [base64.b64encode(pack_idl(state["idl"])).decode(), "base64"]}
            mapping = {PROGRAM: prog_acct, progdata_addr: pd_acct, idl_addr: idl_acct}
            if method == "getAccountInfo":
                return {"context": {"slot": state["slot"]}, "value": mapping[params[0]]}
            return {"context": {"slot": state["slot"]}, "value": [mapping[k] for k in params[0]]}

        with TemporaryDirectory() as tmp:
            store = Path(tmp) / "programs.sqlite3"
            first = inspect_program(PROGRAM, read=fake_rpc, store=store)
            self.assertEqual(first["upgrade_diffs"], [])
            state.update(slot=400_500_000, dep_slot=400_400_000, auth=AUTHORITY_B, code=b"v2-binary-upgraded", idl=idl_v2)
            second = inspect_program(PROGRAM, read=fake_rpc, store=store)
            self.assertEqual(second["revision"], "deployment_changed")
            self.assertEqual(len(second["upgrade_diffs"]), 1)
            d = second["upgrade_diffs"][0]
            self.assertTrue(d["code_changed"])
            self.assertTrue(d["authority_changed"])
            self.assertTrue(d["interface_changed"])
            self.assertEqual(d["interface_diff"]["added_instructions"], ["pause_pool"])
            self.assertEqual(d["interface_diff"]["removed_instructions"], ["legacy_init"])


if __name__ == "__main__":
    unittest.main()
