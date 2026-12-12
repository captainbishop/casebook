"""Pair a finalized Solana CCTP V2 message with its destination receipt."""

import argparse
import json
import os
import re
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from evidence import rpc, valid_key
from solana_trace import load_transaction, numbered_instructions, resolve_accounts


SOLANA_TRANSMITTER = "CCTPV2Sm4AdWt5296sk4P66VBZ7bEhcARwFaaS9YPbeC"
SOLANA_MESSENGER = "CCTPV2vPZJS2u2BBsUoscuikbYjnpFmbFsvVuJdgUMQe"
TRANSMITTER = "0x81d40f21f12a8f0e3252bccb954d722d4c464b64"
MESSAGE_RECEIVED = "0xff48c13eda96b1cceacc6b9edeedc9e9db9d6226afbc30146b720c19d3addb1c"
DOMAINS = {
    0: ("ethereum", 1, "https://ethereum-rpc.publicnode.com", "https://etherscan.io/tx/"),
    3: ("arbitrum", 42161, "https://arb1.arbitrum.io/rpc", "https://arbiscan.io/tx/"),
    6: ("base", 8453, "https://mainnet.base.org", "https://basescan.org/tx/"),
}
IRIS = "https://iris-api.circle.com/v2/messages/5?transactionHash="


def hex_bytes(value):
    if not isinstance(value, str) or not re.fullmatch(r"0x(?:[0-9a-fA-F]{2})*", value):
        raise ValueError("Invalid hex bytes in bridge evidence.")
    return bytes.fromhex(value[2:])


def iris_messages(signature):
    try:
        request = Request(IRIS + signature, headers={"User-Agent": "Casebook/0.1", "Accept": "application/json"})
        with urlopen(request, timeout=10) as response:
            return json.load(response)["messages"]
    except HTTPError as error:
        if error.code == 404:
            return []
        raise


def evm_rpc(domain, method, params):
    chain, _, default, _ = DOMAINS[domain]
    url = os.environ.get(f"CASEBOOK_{chain.upper()}_RPC") or default
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    request = Request(url, data=payload, headers={"Content-Type": "application/json", "User-Agent": "Casebook/0.1"})
    with urlopen(request, timeout=10) as response:
        result = json.load(response)
    if "error" in result:
        raise RuntimeError(result["error"].get("message", "Destination RPC error"))
    return result["result"]


def matches_event(log, message):
    if not isinstance(log, dict) or log.get("removed") or str(log.get("address")).lower() != TRANSMITTER:
        return False
    topics = log.get("topics")
    if not isinstance(topics, list) or len(topics) != 4 or str(topics[0]).lower() != MESSAGE_RECEIVED:
        return False
    try:
        if hex_bytes(topics[2]) != message[12:44] or hex_bytes(topics[3]) != message[144:148].rjust(32, b"\0"):
            return False
        data = hex_bytes(log.get("data"))
    except ValueError:
        return False
    body = message[148:]
    return (data[:32] == message[4:8].rjust(32, b"\0") and data[32:64] == message[44:76]
            and data[64:96] == (96).to_bytes(32, "big") and data[96:128] == len(body).to_bytes(32, "big")
            and data[128:] == body + b"\0" * (-len(body) % 32))


def destination_match(domain, tx_hash, blocks, message, read):
    chain, chain_id, _, explorer = DOMAINS[domain]
    if int(read(domain, "eth_chainId", []), 16) != chain_id:
        raise RuntimeError(f"The destination RPC did not report {chain} mainnet.")
    final = int(read(domain, "eth_getBlockByNumber", ["finalized", False])["number"], 16)
    if tx_hash is None:
        lower, upper = blocks
        if lower > final:
            return None
        logs = read(domain, "eth_getLogs", [{"fromBlock": hex(lower), "toBlock": hex(min(upper, final)),
                                          "address": TRANSMITTER, "topics": [
                                              MESSAGE_RECEIVED, None, "0x" + message[12:44].hex(),
                                          ]}])
        candidates = {log["transactionHash"] for log in logs if matches_event(log, message)}
        if len(candidates) != 1:
            return None
        tx_hash, = candidates
    receipt = read(domain, "eth_getTransactionReceipt", [tx_hash])
    if not receipt or receipt.get("status") != "0x1" or receipt.get("transactionHash", "").lower() != tx_hash.lower():
        return None
    number = receipt["blockNumber"]
    if int(number, 16) > final:
        return None
    block = read(domain, "eth_getBlockByNumber", [number, False])
    if not block or block.get("hash") != receipt.get("blockHash"):
        return None
    logs = [log for log in receipt["logs"] if matches_event(log, message)]
    if len(logs) != 1:
        return None
    return {"chain": chain, "chain_id": chain_id, "transaction": tx_hash, "block": int(number, 16),
            "block_hash": receipt["blockHash"], "log_index": int(logs[0]["logIndex"], 16),
            "source": explorer + tx_hash}


def pair_bridge(signature, *, destination=None, blocks=None, read=None, messages=None, read_destination=None):
    if not valid_key(signature, 64):
        raise ValueError("Enter a finalized Solana source signature.")
    if destination is not None and (not isinstance(destination, str) or not re.fullmatch(r"0x[0-9a-fA-F]{64}", destination)):
        raise ValueError("Enter a 32-byte EVM transaction hash.")
    if destination is not None and blocks is not None:
        raise ValueError("Supply a destination hash or a block range.")
    if blocks is not None and (len(blocks) != 2 or any(type(n) is not int for n in blocks)
                               or not 0 <= blocks[0] <= blocks[1] < blocks[0] + 1000):
        raise ValueError("Supply an ordered range of up to 1000 destination blocks.")
    raw, message, meta = load_transaction(signature, "json", read or rpc)
    accounts = resolve_accounts(message, meta)
    paths = [path for path, _, _, row in numbered_instructions(message, meta)
             if 0 <= row["programIdIndex"] < len(accounts)
             and accounts[row["programIdIndex"]]["address"] == SOLANA_TRANSMITTER]
    if "err" not in meta or meta["err"] is not None or not paths:
        raise ValueError("The finalized receipt does not show a successful CCTP V2 transmitter invocation.")
    records = (messages or iris_messages)(signature)
    if not isinstance(records, list):
        raise RuntimeError("Circle did not return a message list.")
    pairs = []
    for record in records:
        raw_message = record.get("message")
        if raw_message in (None, "", "0x"):
            pairs.append({"status": "source_message_pending", "attestation_status": record.get("status"),
                          "destination": None})
            continue
        payload = hex_bytes(raw_message)
        if len(payload) < 148 or payload[:8] != b"\0\0\0\x01\0\0\0\x05":
            raise RuntimeError("Circle returned a message outside the Solana CCTP V2 layout.")
        domain = int.from_bytes(payload[8:12], "big")
        row = {"destination_domain": domain, "nonce": "0x" + payload[12:44].hex(),
               "attestation_status": record.get("status"), "destination": None, "status": "source_message"}
        if domain not in DOMAINS:
            row["status"] = "destination_unsupported"
        elif destination is not None or blocks is not None:
            row["destination"] = destination_match(domain, destination, blocks, payload, read_destination or evm_rpc)
            row["status"] = "paired" if row["destination"] else "destination_unresolved"
        pairs.append(row)
    return {"protocol": "Circle CCTP V2", "source_signature": signature, "source_slot": raw["slot"],
            "source": "https://explorer.solana.com/tx/" + signature, "transmitter_paths": paths,
            "message_source": IRIS + signature, "status": "messages_found" if pairs else "source_message_unresolved",
            "messages": pairs}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("signature")
    targets = parser.add_mutually_exclusive_group()
    targets.add_argument("--destination")
    targets.add_argument("--blocks", type=int, nargs=2, metavar=("FIRST", "LAST"))
    args = parser.parse_args()
    try:
        print(json.dumps(pair_bridge(args.signature, destination=args.destination, blocks=args.blocks), indent=2))
    except (LookupError, OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"{error}\n")
