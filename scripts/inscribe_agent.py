"""Tier 2 (Arweave/Irys paid in SOL) and Tier 3 (chunked Solana Memo v2) on-chain inscription packager.

Packages Casebook's Lean 4 verification kernel (proofs/Casebook.lean) and Anadu's canonical
tool/prompt specification into deterministic, cryptographically verifiable payloads:
  - Tier 2: Arweave / Irys permanent bundle manifest (paid in SOL) + compact Solana Memo pointer.
  - Tier 3: Raw-bytes compressed Solana Memo v2 chunks (<= 500 UTF-8 bytes each) inscribed directly
            onto Solana mainnet with lossless reassembly and SHA-256 verification.
"""

import argparse
import base64
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
from pathlib import Path
import zlib

from evidence import ROOT, rpc, valid_key

try:
    from solders.hash import Hash as SolHash
    from solders.instruction import AccountMeta, Instruction
    from solders.message import Message
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
except Exception:  # pragma: no cover
    SolHash = AccountMeta = Instruction = Message = Pubkey = Transaction = None

MEMO_V2_PROGRAM = "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr"
BASE_TX_FEE_LAMPORTS = 5_000
MAX_MEMO_BYTES = 500


def _sha256_bytes(data):
    return sha256(data).hexdigest()


def _load_lean_kernel():
    lean_path = ROOT / "proofs" / "Casebook.lean"
    raw = lean_path.read_bytes()
    return {
        "path": "proofs/Casebook.lean",
        "bytes": raw,
        "size_bytes": len(raw),
        "sha256": _sha256_bytes(raw),
    }


def _build_brain_spec():
    from anadu_study import CONVERSATIONAL_PROMPT, PROMPT, TOOL_FIELDS

    spec = {
        "schema": "casebook.anadu-spec.v1",
        "agent": "Anadu",
        "base_architecture": "Qwen4-35B-A3B",
        "adapter_format": "PEFT LoRA rank-16",
        "tools": sorted(TOOL_FIELDS.keys()),
        "tool_schemas": {k: sorted(v) for k, v in sorted(TOOL_FIELDS.items())},
        "study_prompt_sha256": _sha256_bytes(PROMPT.encode("utf-8")),
        "conversational_prompt_sha256": _sha256_bytes(CONVERSATIONAL_PROMPT.encode("utf-8")),
        "study_prompt": PROMPT,
        "conversational_prompt": CONVERSATIONAL_PROMPT,
    }
    raw = json.dumps(spec, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return {
        "spec": spec,
        "bytes": raw,
        "size_bytes": len(raw),
        "sha256": _sha256_bytes(raw),
    }


def encode_memo_chunks(kind, raw_bytes, *, max_memo_bytes=MAX_MEMO_BYTES):
    """Compress raw bytes with zlib and split into deterministic Solana Memo v2 UTF-8 frames."""
    if not isinstance(raw_bytes, (bytes, bytearray)):
        raise ValueError("raw_bytes must be bytes.")
    raw = bytes(raw_bytes)
    digest = _sha256_bytes(raw)
    compressed = zlib.compress(raw, level=9)
    encoded = base64.b64encode(compressed).decode("ascii")

    # Format: CB3|<kind>|<idx>/<total>|<sha12>|<payload>
    # Reserve conservative header length so every chunk strictly satisfies len(utf8) <= max_memo_bytes
    est_total = max(1, math.ceil(len(encoded) / max(64, max_memo_bytes - 44)))
    while True:
        sample_hdr = f"CB3|{kind}|{est_total}/{est_total}|{digest[:12]}|"
        payload_budget = max_memo_bytes - len(sample_hdr.encode("utf-8"))
        if payload_budget < 32:
            raise ValueError("max_memo_bytes is too small for framing header.")
        pieces = [encoded[i:i + payload_budget] for i in range(0, len(encoded), payload_budget)] or [""]
        if len(pieces) <= est_total:
            total = len(pieces)
            break
        est_total = len(pieces)

    chunks = []
    for idx, piece in enumerate(pieces, start=1):
        memo_text = f"CB3|{kind}|{idx}/{total}|{digest[:12]}|{piece}"
        byte_len = len(memo_text.encode("utf-8"))
        if byte_len > max_memo_bytes:
            raise RuntimeError(f"Chunk {idx}/{total} exceeded {max_memo_bytes} bytes ({byte_len}).")
        chunks.append({
            "index": idx,
            "total": total,
            "kind": kind,
            "memo_program": MEMO_V2_PROGRAM,
            "memo_utf8": memo_text,
            "bytes": byte_len,
        })
    return {
        "kind": kind,
        "raw_bytes": len(raw),
        "compressed_bytes": len(compressed),
        "base64_bytes": len(encoded),
        "sha256": digest,
        "chunk_count": len(chunks),
        "estimated_base_fee_lamports": len(chunks) * BASE_TX_FEE_LAMPORTS,
        "estimated_base_fee_sol": round((len(chunks) * BASE_TX_FEE_LAMPORTS) / 1e9, 6),
        "chunks": chunks,
    }


def verify_and_reassemble_memo_chunks(chunks, *, expected_sha256=None):
    """Reassemble CB3 Solana Memo v2 chunks and verify lossless SHA-256 integrity."""
    if not isinstance(chunks, list) or not chunks:
        raise ValueError("Provide a non-empty list of memo chunks.")
    parsed = []
    kinds = set()
    prefixes = set()
    totals = set()
    for entry in chunks:
        text = entry.get("memo_utf8") if isinstance(entry, dict) else str(entry)
        parts = text.split("|", 4)
        if len(parts) != 5 or parts[0] != "CB3":
            raise ValueError("Malformed CB3 memo frame.")
        _, kind, seq, sha_prefix, payload = parts
        if "/" not in seq:
            raise ValueError("Malformed sequence counter in CB3 frame.")
        idx_s, tot_s = seq.split("/", 1)
        idx, tot = int(idx_s), int(tot_s)
        kinds.add(kind)
        prefixes.add(sha_prefix)
        totals.add(tot)
        parsed.append((idx, payload))

    if len(kinds) != 1 or len(prefixes) != 1 or len(totals) != 1:
        raise ValueError("Inconsistent kind, hash prefix, or total count across CB3 chunks.")
    total = next(iter(totals))
    parsed.sort(key=lambda item: item[0])
    indices = [idx for idx, _ in parsed]
    if indices != list(range(1, total + 1)):
        raise ValueError(f"Missing or duplicate CB3 chunk indices: got {indices}, expected 1..{total}.")

    b64_joined = "".join(payload for _, payload in parsed)
    raw = zlib.decompress(base64.b64decode(b64_joined.encode("ascii")))
    digest = _sha256_bytes(raw)
    sha_prefix = next(iter(prefixes))
    if not digest.startswith(sha_prefix):
        raise ValueError(f"SHA-256 prefix mismatch: computed {digest[:12]}, header had {sha_prefix}.")
    if expected_sha256 and digest != expected_sha256:
        raise ValueError(f"Expected SHA-256 {expected_sha256}, got {digest}.")

    return {
        "verified": True,
        "kind": next(iter(kinds)),
        "chunk_count": total,
        "raw_bytes": len(raw),
        "sha256": digest,
        "content_utf8": raw.decode("utf-8", errors="replace"),
    }


def build_inscription_manifest(*, adapter_sha256=None, adapter_size_mb=180.0):
    """Build both Tier 2 (Arweave/Irys SOL) and Tier 3 (chunked Solana Memo v2) inscription payloads."""
    lean = _load_lean_kernel()
    brain = _build_brain_spec()

    # Tier 3: direct on-chain Solana Memo v2 raw-bytes frames for Lean 4 kernel + Anadu brain spec
    lean_memo = encode_memo_chunks("lean4", lean["bytes"])
    brain_memo = encode_memo_chunks("anadu", brain["bytes"])

    # Lossless round-trip self-check
    lean_rt = verify_and_reassemble_memo_chunks(lean_memo["chunks"], expected_sha256=lean["sha256"])
    brain_rt = verify_and_reassemble_memo_chunks(brain_memo["chunks"], expected_sha256=brain["sha256"])

    # Tier 2: Arweave / Irys permanent bundle manifest paid in SOL + 1 Solana Memo pointer tx
    manifest_body = {
        "schema": "casebook.solana-inscription.v1",
        "agent": "Anadu",
        "artifacts": {
            "lean_kernel": {
                "path": lean["path"],
                "size_bytes": lean["size_bytes"],
                "sha256": lean["sha256"],
            },
            "brain_spec": {
                "size_bytes": brain["size_bytes"],
                "sha256": brain["sha256"],
                "tool_count": len(brain["spec"]["tools"]),
            },
            "lora_adapter": {
                "architecture": "Qwen4-35B-A3B Rank-16 PEFT LoRA",
                "estimated_size_mb": round(float(adapter_size_mb), 2),
                "sha256": adapter_sha256 or "attach-safetensors-sha256-before-upload",
            },
        },
    }
    manifest_sha256 = _sha256_bytes(
        json.dumps(manifest_body, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    )
    pointer_memo = f"CB2|anadu|{manifest_sha256[:16]}|lean:{lean['sha256'][:12]}|irys:PENDING_TXID"

    # Approximate Arweave/Irys cost at ~$0.01/MB (~0.00007 SOL/MB at $140/SOL; informational estimate only)
    est_irys_usd = round(max(0.05, float(adapter_size_mb) * 0.01), 2)
    total_t3_txs = lean_memo["chunk_count"] + brain_memo["chunk_count"]
    total_t3_sol = round((total_t3_txs * BASE_TX_FEE_LAMPORTS) / 1e9, 6)

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "memo_program": MEMO_V2_PROGRAM,
        "manifest_sha256": manifest_sha256,
        "artifacts": manifest_body["artifacts"],
        "tier2_arweave_irys": {
            "tier": "Tier 2 · Permanent Storage (Arweave / Irys paid in SOL) + Solana Pointer",
            "recommended_for": "Full LoRA adapter weights (~150-250 MB) + Lean 4 kernel + Brain Spec",
            "estimated_storage_usd": est_irys_usd,
            "pointer_tx_fee_sol": round(BASE_TX_FEE_LAMPORTS / 1e9, 6),
            "pointer_memo_template": pointer_memo,
            "irys_tags": [
                {"name": "App-Name", "value": "Casebook"},
                {"name": "Agent", "value": "Anadu"},
                {"name": "Schema", "value": "casebook.solana-inscription.v1"},
                {"name": "Manifest-SHA256", "value": manifest_sha256},
                {"name": "Lean-Kernel-SHA256", "value": lean["sha256"]},
                {"name": "Content-Type", "value": "application/json"},
            ],
            "manifest": manifest_body,
        },
        "tier3_solana_memo_raw": {
            "tier": "Tier 3 · Direct On-Chain Solana Memo v2 Raw-Bytes Inscription",
            "recommended_for": "Immutable on-chain inscription of proofs/Casebook.lean + Anadu brain/tool spec directly in Solana ledger history",
            "total_transactions": total_t3_txs,
            "estimated_base_fee_sol": total_t3_sol,
            "roundtrip_verified": bool(lean_rt["verified"] and brain_rt["verified"]),
            "lean_kernel": lean_memo,
            "brain_spec": brain_memo,
        },
        "note": (
            "Non-custodial inscription builder: Casebook builds unsigned Solana Memo v2 transactions for your connected "
            "wallet to review and sign directly (Phantom, Solflare, Jupiter, Backpack, OKX, or Wallet Standard)."
        ),
    }


def build_unsigned_memo_tx(payer_pubkey, memo_utf8, *, rpc_fn=None):
    """Build an unsigned Solana Memo v2 transaction for client-side wallet signing (zero private keys on server)."""
    if Pubkey is None or Transaction is None:
        raise RuntimeError("solders is required to build unsigned Solana Memo transactions.")
    payer_str = str(payer_pubkey or "").strip()
    if not valid_key(payer_str, 32):
        raise ValueError("Provide a valid Base58 Solana fee-payer wallet address.")
    memo_text = str(memo_utf8 or "").strip()
    memo_bytes = memo_text.encode("utf-8")
    if not memo_bytes or len(memo_bytes) > MAX_MEMO_BYTES:
        raise ValueError(f"Memo payload must be between 1 and {MAX_MEMO_BYTES} UTF-8 bytes.")

    call_rpc = rpc_fn or rpc
    bh_resp = call_rpc("getLatestBlockhash", [{"commitment": "finalized"}])
    bh_val = (bh_resp or {}).get("value") or {}
    blockhash_str = bh_val.get("blockhash")
    if not blockhash_str:
        raise RuntimeError("Solana RPC did not return a finalized blockhash.")

    payer = Pubkey.from_string(payer_str)
    memo_prog = Pubkey.from_string(MEMO_V2_PROGRAM)
    ix = Instruction(memo_prog, memo_bytes, [AccountMeta(payer, True, True)])
    msg = Message.new_with_blockhash([ix], payer, SolHash.from_string(blockhash_str))
    tx = Transaction.new_unsigned(msg)
    raw_tx = bytes(tx)
    return {
        "payer": payer_str,
        "memo_program": MEMO_V2_PROGRAM,
        "blockhash": blockhash_str,
        "last_valid_block_height": bh_val.get("lastValidBlockHeight"),
        "memo_bytes": len(memo_bytes),
        "unsigned_tx_base64": base64.b64encode(raw_tx).decode("ascii"),
    }


def broadcast_signed_memo_tx(signed_tx_base64, *, rpc_fn=None):
    """Verify a client-signed tx contains strictly Memo v2 instructions, then broadcast to Solana mainnet."""
    if Transaction is None or Pubkey is None:
        raise RuntimeError("solders is required to validate signed Solana Memo transactions.")
    b64 = str(signed_tx_base64 or "").strip()
    if not b64 or len(b64) > 4096:
        raise ValueError("Provide a valid signed base64 transaction.")
    try:
        raw = base64.b64decode(b64, validate=True)
        tx = Transaction.from_bytes(raw)
    except Exception as err:
        raise ValueError(f"Invalid signed Solana transaction bytes: {err}") from None

    keys = [str(k) for k in tx.message.account_keys]
    ixs = list(tx.message.instructions)
    if not ixs:
        raise ValueError("Signed transaction contains no instructions.")
    for ix in ixs:
        prog = keys[ix.program_id_index] if ix.program_id_index < len(keys) else ""
        if prog != MEMO_V2_PROGRAM:
            raise ValueError("Inscription broadcast only permits Memo v2 instructions.")

    call_rpc = rpc_fn or rpc
    sig = call_rpc("sendTransaction", [b64, {"encoding": "base64", "preflightCommitment": "confirmed", "maxRetries": 3}])
    if not isinstance(sig, str) or not sig:
        raise RuntimeError("Solana RPC did not return a transaction signature.")
    return {
        "signature": sig,
        "explorer_url": f"https://explorer.solana.com/tx/{sig}",
        "memo_program": MEMO_V2_PROGRAM,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adapter-sha256", help="Optional SHA-256 of adapter_model.safetensors")
    parser.add_argument("--adapter-mb", type=float, default=180.0, help="Adapter size in MB for Tier 2 estimate")
    args = parser.parse_args()
    print(json.dumps(build_inscription_manifest(adapter_sha256=args.adapter_sha256, adapter_size_mb=args.adapter_mb), indent=2))
