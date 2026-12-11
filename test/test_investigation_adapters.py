from pathlib import Path
import sys
import unittest

from solders.pubkey import Pubkey
from solders.signature import Signature


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from attribution import TOKEN, USDC, attribute_address
from cctp import MESSAGE_RECEIVED, SOLANA_TRANSMITTER, TRANSMITTER, pair_bridge
from launch_cohorts import launch_cohorts


OWNER_A, OWNER_B, PAYER, MINT = (str(Pubkey.from_bytes(bytes([i]) * 32)) for i in range(30, 34))
ANCHOR, SECOND = (str(Signature.from_bytes(bytes([i]) * 64)) for i in range(34, 36))
DESTINATION = "0x" + "a1" * 32
BLOCK_HASH = "0x" + "a2" * 32


class InvestigationAdaptersTests(unittest.TestCase):
    def test_verified_labels_require_a_matching_account_kind(self):
        def source(kind):
            return lambda *_: {"context": {"slot": 40}, "value": {
                "executable": False, "owner": TOKEN, "data": {"parsed": {"type": kind}},
            }}

        result = attribute_address(USDC, read=source("mint"))
        self.assertEqual(result["status"], "published_address_confirmed")
        self.assertEqual(result["label"]["entity"], "Circle")
        self.assertEqual(attribute_address(USDC, read=source("account"))["status"], "account_type_mismatch")
        self.assertEqual(attribute_address(OWNER_A, read=source("mint"))["status"], "unattributed")

    def test_same_slot_and_shared_payer_are_evidence_leads(self):
        def read(method, args):
            if method == "getSignaturesForAddress":
                return [{"signature": SECOND, "slot": 101, "err": None}]
            signature = args[0]
            owner = OWNER_A if signature == ANCHOR else OWNER_B
            initialize = {"programId": TOKEN, "parsed": {"type": "initializeMint2", "info": {"mint": MINT}}}
            return {"slot": 101, "transaction": {"signatures": [signature], "message": {
                "accountKeys": [{"pubkey": PAYER, "signer": True}, {"pubkey": owner}],
                "instructions": [initialize] if signature == ANCHOR else [],
            }}, "meta": {"err": None, "preTokenBalances": [], "postTokenBalances": [
                {"accountIndex": 1, "mint": MINT, "owner": owner, "uiTokenAmount": {"amount": "100"}},
            ]}}

        report = launch_cohorts(MINT, ANCHOR, read=read)
        self.assertEqual(report["anchor_kind"], "mint_initialization")
        self.assertEqual(report["coverage"]["bundle_membership"], "unverified")
        self.assertEqual({row["signal"] for row in report["coordination_signals"]}, {"same_slot", "shared_fee_payer"})
        for signal in report["coordination_signals"]:
            self.assertEqual(set(signal["owners"]), {OWNER_A, OWNER_B})
            self.assertEqual(len(signal["evidence"]), 2)

    def test_cctp_requires_exact_finalized_message_event(self):
        def source_rpc(*_):
            return {"slot": 15, "transaction": {"signatures": [ANCHOR], "message": {
                "header": {"numRequiredSignatures": 1, "numReadonlySignedAccounts": 0, "numReadonlyUnsignedAccounts": 1},
                "accountKeys": [PAYER, SOLANA_TRANSMITTER],
                "instructions": [{"programIdIndex": 1, "data": "2", "accounts": [0]}],
            }}, "meta": {"err": None}}

        def word(n):
            return n.to_bytes(32, "big")

        nonce, sender, body = b"a" * 32, b"b" * 32, b"message body"
        payload = (word(1)[-4:] + word(5)[-4:] + word(6)[-4:] + nonce + sender + bytes(64)
                   + word(1000)[-4:] + word(2000)[-4:] + body)
        log = {"address": TRANSMITTER, "topics": [MESSAGE_RECEIVED, "0x" + word(1).hex(),
                                                 "0x" + nonce.hex(), "0x" + word(2000).hex()],
               "data": "0x" + (word(5) + sender + word(96) + word(len(body)) + body.ljust(32, b"\0")).hex(),
               "logIndex": "0x3"}

        def destination_rpc(finalized, mismatched=False):
            def read(domain, method, args):
                self.assertEqual(domain, 6)
                if method == "eth_chainId":
                    return "0x2105"
                if method == "eth_getBlockByNumber":
                    return {"number": hex(finalized), "hash": BLOCK_HASH}
                if method == "eth_getTransactionReceipt":
                    event = {**log, "data": log["data"][:-2] + "01"} if mismatched else log
                    return {"status": "0x1", "transactionHash": DESTINATION, "blockNumber": "0x20",
                            "blockHash": BLOCK_HASH, "logs": [event]}
                raise AssertionError(method)
            return read

        for final, mismatch, expected in ((48, False, "paired"), (31, False, "destination_unresolved"),
                                           (48, True, "destination_unresolved")):
            result = pair_bridge(ANCHOR, destination=DESTINATION, read=source_rpc,
                                 messages=lambda _: [{"message": "0x" + payload.hex(), "status": "complete"}],
                                 read_destination=destination_rpc(final, mismatch))
            self.assertEqual(result["messages"][0]["status"], expected)
            if expected == "paired":
                self.assertEqual(result["messages"][0]["destination"]["log_index"], 3)
