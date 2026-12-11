from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from solders.pubkey import Pubkey


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from solana_trace import trace_transaction
from test_programs import AUTHORITY, PROGRAM, ProgramRpc


SIGNATURE = "5rX1zsoVmv7CD3mFYPcpfx6YGhGHNCFdk5HHx2K6ohkAKrwGQkyywH4SCPJDFFAfB2FVFJp4Sukkbv4eQJ2PE5Mh"
TOKEN_2022 = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
VAULT = str(Pubkey.from_bytes(bytes([32]) * 32))
MINT = str(Pubkey.from_bytes(bytes([33]) * 32))


class TraceRpc(ProgramRpc):
    def __call__(self, method, params):
        if method != "getTransaction":
            return super().__call__(method, params)
        if params[0] != SIGNATURE:
            raise AssertionError("Unexpected transaction signature.")
        parsed = params[1]["encoding"] == "jsonParsed"
        outer = {"programIdIndex": 1, "accounts": [3], "data": "J", "stackHeight": 1}
        inner = [
            {"programIdIndex": 2, "accounts": [3, 4], "data": "2", "stackHeight": 2},
            {"programIdIndex": 1, "accounts": [3], "data": "J", "stackHeight": 3},
        ]
        if parsed:
            outer = {"programId": PROGRAM}
            inner = [{"programId": TOKEN_2022, "parsed": {"type": "transferChecked"}},
                     {"programId": PROGRAM}]
        return {
            "slot": 82, "version": 0, "blockTime": 0,
            "transaction": {"signatures": [SIGNATURE], "message": {
                "accountKeys": [AUTHORITY, PROGRAM, TOKEN_2022],
                "header": {"numRequiredSignatures": 1, "numReadonlySignedAccounts": 0, "numReadonlyUnsignedAccounts": 2},
                "addressTableLookups": [{"accountKey": AUTHORITY, "writableIndexes": [0], "readonlyIndexes": [1]}],
                "instructions": [outer],
            }},
            "meta": {
                "err": None, "fee": 5,
                "loadedAddresses": {"writable": [VAULT], "readonly": [MINT]},
                "innerInstructions": [{"index": 0, "instructions": inner}],
                "preBalances": [100, 0, 0, 10, 0], "postBalances": [92, 0, 0, 13, 0],
                "preTokenBalances": [{"accountIndex": 3, "mint": MINT, "programId": TOKEN_2022, "owner": AUTHORITY,
                                      "uiTokenAmount": {"amount": "9007199254740994", "decimals": 6}}],
                "postTokenBalances": [{"accountIndex": 3, "mint": MINT, "programId": TOKEN_2022, "owner": AUTHORITY,
                                       "uiTokenAmount": {"amount": "9007199254741000", "decimals": 6}}],
                "logMessages": ["Program log: a captured message"],
            },
        }


class TransactionTraceTests(unittest.TestCase):
    def test_trace_resolves_lookup_accounts_nested_calls_and_atomic_balances(self):
        with TemporaryDirectory() as d:
            result = trace_transaction(SIGNATURE, program=PROGRAM, read=TraceRpc(), store=Path(d) / "programs.sqlite")
        self.assertEqual(result["accounts"][3]["address"], VAULT)
        self.assertEqual(result["accounts"][3]["origin"], "lookup_table")
        self.assertEqual(result["accounts"][3]["writable"], True)
        self.assertEqual([r["path"] for r in result["instructions"]], ["0", "0.0", "0.1"])
        self.assertEqual(result["instructions"][2]["parent"], "0.0")
        self.assertEqual(result["instructions"][2]["accounts"][0]["address"], VAULT)
        self.assertEqual(result["instructions"][0]["decoded"]["instruction"], "deposit")
        self.assertEqual(result["instructions"][1]["rpc_parsed"]["type"], "transferChecked")
        row, = result["balance_changes"]["tokens"]
        self.assertEqual(row["delta_atomic"], "6")
        self.assertEqual(row["program_after"], TOKEN_2022)
        self.assertEqual(result["balance_totals"], {"opening": "110", "closing": "105", "fee": "5", "accounts": 5})

    def test_trace_does_not_apply_current_interface_to_an_older_tx(self):
        rpc = TraceRpc()
        rpc.slot, rpc.deployment = 105, 100
        with TemporaryDirectory() as d:
            result = trace_transaction(SIGNATURE, program=PROGRAM, read=rpc, store=Path(d) / "programs.sqlite")
        self.assertIsNone(result["instructions"][0]["decoded"])
        self.assertEqual(result["programs"][PROGRAM]["trace_interface"], "receipt_predates_deployment")
        self.assertEqual(result["instructions"][0]["data_base58"], "J")

    def test_trace_preserves_lookup_positions_when_the_provider_omits_addresses(self):
        fixture = TraceRpc()

        def read(method, params):
            result = fixture(method, params)
            if method == "getTransaction" and params[1]["encoding"] == "json":
                result["meta"].pop("loadedAddresses")
            return result

        with TemporaryDirectory() as d:
            result = trace_transaction(SIGNATURE, program=PROGRAM, read=read, store=Path(d) / "programs.sqlite")
        self.assertEqual(result["coverage"]["lookup_addresses"], "incomplete")
        self.assertIsNone(result["accounts"][3]["address"])
        self.assertEqual(result["accounts"][3]["table_index"], 0)
        self.assertIsNone(result["instructions"][0]["accounts"][0]["address"])
