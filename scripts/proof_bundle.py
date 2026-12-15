"""Verifiable forensic proof bundles: canonical SHA-256 receipts, Lean 4 re-verification, and Ed25519 publishing."""

from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
import re
import sqlite3
from uuid import uuid4

from cases import _clean_owner, _store_path
from evidence import valid_key
from verification import CLAIM_THEOREMS, check_claims, check_with_lean
from wallet_auth import _decode_signature

try:
    from solders.pubkey import Pubkey
except ImportError:  # pragma: no cover - optional fallback if solders unavailable
    Pubkey = None


SCHEMA_VERSION = "casebook.proof-bundle.v1"
ATTESTATION_SCHEME = "solana-ed25519-v1"
VALID_CATEGORIES = ("incident", "pre-trade", "bounty", "research")
BUNDLE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{6,64}$")

BUNDLE_SCHEMA = """
CREATE TABLE IF NOT EXISTS published_bundles (
    id TEXT PRIMARY KEY,
    owner_wallet TEXT NOT NULL DEFAULT 'local',
    author_wallet TEXT,
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT 'incident',
    bundle_sha256 TEXT NOT NULL,
    receipts_root TEXT NOT NULL,
    receipt_count INTEGER NOT NULL DEFAULT 0,
    proof_count INTEGER NOT NULL DEFAULT 0,
    signed INTEGER NOT NULL DEFAULT 0,
    bundle_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bundles_owner_created ON published_bundles(owner_wallet, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_bundles_created ON published_bundles(created_at DESC);
"""

_VERIFIED_STATUSES = {"verified", "reconciled"}
_FAILED_STATUSES = {"contradicted", "different"}
_CLAIM_INPUT_KEYS = (
    "kind", "claim", "terms", "value", "unitsPerDollar", "cents",
    "cutoff", "times", "owners", "count", "hops",
    "opening", "closing", "fee", "source_slot", "target_slot",
    "signature", "slot", "asset", "tx", "mint", "account",
)


def _now():
    return datetime.now(timezone.utc).isoformat()


def _connect(store=None):
    db = sqlite3.connect(_store_path(store), timeout=10)
    db.row_factory = sqlite3.Row
    db.executescript(BUNDLE_SCHEMA)
    return db


def _canonical_json(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def _sha256_text(text):
    return sha256(text.encode("utf-8")).hexdigest()


def _sha256_obj(obj):
    return _sha256_text(_canonical_json(obj))


def _sanitize_bundle_id(raw_id=None):
    if raw_id is None or str(raw_id).strip() == "":
        return f"bnd-{uuid4().hex[:12]}"
    bid = str(raw_id).strip()
    if not BUNDLE_ID_RE.fullmatch(bid):
        raise ValueError("Bundle ID must be 6 to 64 alphanumeric, dash, or underscore characters.")
    return bid


def _normalize_receipts(observations):
    """Extract tool observations into canonical receipt records with individual SHA-256 digests."""
    receipts = []
    if not isinstance(observations, list):
        return receipts
    for idx, obs in enumerate(observations, start=1):
        if not isinstance(obs, dict) or isinstance(obs.get("proof"), dict):
            continue
        req = obs.get("request")
        res = obs.get("result")
        if not (isinstance(req, dict) and isinstance(res, dict)):
            continue
        evidence_id = str(obs.get("evidence") or f"E{len(receipts) + 1}").strip()[:32]
        tool = str(req.get("tool") or "tool").strip()[:48]
        receipts.append({
            "index": idx,
            "evidence": evidence_id,
            "tool": tool,
            "request": req,
            "result": res,
            "sha256": _sha256_obj({"request": req, "result": res}),
        })
    return receipts


def _receipts_merkle_root(receipts):
    """Compute a deterministic commitment over all ordered receipt SHA-256 hashes."""
    if not receipts:
        return _sha256_text("empty")
    hashes = [str(r.get("sha256") or "") for r in receipts]
    return _sha256_obj(hashes)


def _normalize_proofs(observations, proofs):
    """Merge explicit proofs and observation-embedded proofs, preserving verifiable inputs."""
    merged = []
    seen = set()

    def _add(entry):
        if not isinstance(entry, dict):
            return
        record = {
            "kind": str(entry.get("kind") or entry.get("claim") or "proof").strip(),
            "status": str(entry.get("status") or "unresolved").strip(),
            "theorem": str(entry.get("theorem") or "").strip(),
            "checker": str(entry.get("checker") or "Lean 4").strip(),
        }
        for key in _CLAIM_INPUT_KEYS:
            if key in entry and entry[key] is not None and key not in record:
                record[key] = entry[key]
        sig = _canonical_json(record)
        if sig not in seen:
            seen.add(sig)
            merged.append(record)

    if isinstance(proofs, list):
        for p in proofs:
            _add(p)
    if isinstance(observations, list):
        for obs in observations:
            if isinstance(obs, dict) and isinstance(obs.get("proof"), dict):
                _add(obs["proof"])
    return merged


def _normalize_graph(payload):
    graph = payload.get("graph")
    if not isinstance(graph, dict):
        assembled = payload.get("assembled_case")
        if isinstance(assembled, dict) and isinstance(assembled.get("graph"), dict):
            graph = assembled["graph"]
    if not isinstance(graph, dict):
        graph = {}
    return {
        "nodes": graph.get("nodes") if isinstance(graph.get("nodes"), list) else [],
        "edges": graph.get("edges") if isinstance(graph.get("edges"), list) else [],
        "memos": graph.get("memos") if isinstance(graph.get("memos"), list) else [],
    }


def _normalize_report(report):
    if not isinstance(report, dict):
        return {}
    out = {}
    for key in ("title", "thread_text", "social_thread_text", "markdown", "law_enforcement_brief", "receipt_count", "proof_count", "post_count", "social_post_count"):
        if key in report and report[key] is not None:
            out[key] = report[key]
    if isinstance(report.get("posts"), list):
        out["posts"] = report["posts"]
    if isinstance(report.get("social_posts"), list):
        out["social_posts"] = report["social_posts"]
    if isinstance(report.get("cex_freeze_targets"), list):
        out["cex_freeze_targets"] = report["cex_freeze_targets"]
    if isinstance(report.get("metrics"), dict):
        out["metrics"] = report["metrics"]
    if isinstance(report.get("timeline"), list):
        out["timeline"] = report["timeline"]
    return out


def _compute_digests(title, summary, category, payload_obj):
    receipts = payload_obj.get("receipts") or []
    proofs = payload_obj.get("proofs") or []
    graph = payload_obj.get("graph") or {}
    report = payload_obj.get("report") or {}
    return {
        "receipts_merkle_root": _receipts_merkle_root(receipts),
        "proofs_sha256": _sha256_obj(proofs),
        "graph_sha256": _sha256_obj(graph),
        "report_sha256": _sha256_obj(report),
        "bundle_sha256": _sha256_obj({
            "schema": SCHEMA_VERSION,
            "title": title,
            "summary": summary,
            "category": category,
            "payload": payload_obj,
        }),
    }


def build_signing_message(bundle_sha256, receipts_root, title, author_wallet):
    """Build the deterministic human-readable message signed off-chain by a Solana wallet."""
    return (
        "Casebook Verifiable Proof Bundle v1\n"
        f"Bundle Hash: {bundle_sha256}\n"
        f"Receipts Root: {receipts_root}\n"
        f"Title: {str(title or '')[:160]}\n"
        f"Author: {author_wallet}"
    )


def prepare_bundle(payload, *, author_wallet=None):
    """Assemble a canonical proof bundle and optional Ed25519 signing challenge message."""
    if not isinstance(payload, dict):
        raise ValueError("Bundle payload must be a JSON object.")

    wallet = None
    if author_wallet and str(author_wallet).strip() not in ("", "local"):
        addr = str(author_wallet).strip()
        if not valid_key(addr, 32):
            raise ValueError("Provide a valid Base58 Solana author wallet.")
        wallet = addr

    raw_title = str(payload.get("title") or payload.get("question") or "").strip().replace("\n", " ")
    title = (raw_title or "Forensic Investigation Bundle")[:160]
    summary = str(payload.get("summary") or "").strip()[:1000]
    category = str(payload.get("category") or "incident").strip().lower()
    if category not in VALID_CATEGORIES:
        raise ValueError(f"Category must be one of: {', '.join(VALID_CATEGORIES)}.")

    observations = payload.get("observations") or []
    receipts = _normalize_receipts(observations)
    proofs = _normalize_proofs(observations, payload.get("proofs"))
    payload_obj = {
        "question": str(payload.get("question") or "").strip()[:1000],
        "answer": str(payload.get("answer") or ""),
        "model": str(payload.get("model") or "Anadu").strip()[:80],
        "receipts": receipts,
        "proofs": proofs,
        "graph": _normalize_graph(payload),
        "report": _normalize_report(payload.get("report")),
    }
    digests = _compute_digests(title, summary, category, payload_obj)
    bundle_id = _sanitize_bundle_id(payload.get("bundle_id"))

    bundle = {
        "schema": SCHEMA_VERSION,
        "bundle_id": bundle_id,
        "title": title,
        "summary": summary,
        "category": category,
        "created_at": _now(),
        "author_wallet": wallet,
        "digests": digests,
        "payload": payload_obj,
        "attestation": None,
    }
    signing_message = (
        build_signing_message(digests["bundle_sha256"], digests["receipts_merkle_root"], title, wallet)
        if wallet else None
    )
    return {"bundle": bundle, "signing_message": signing_message}


def _reverify_lean_proofs(proofs, *, run_lean=True):
    """Re-run Lean 4 over every proof carrying verifiable integer/hop inputs."""
    if not run_lean:
        return {"status": "skipped", "ok": True, "checked": 0, "verified": 0, "mismatches": [], "lean_available": None}

    batch_indices = []
    batch_claims = []
    direct_checks = []

    for idx, proof in enumerate(proofs):
        if not isinstance(proof, dict):
            continue
        kind = str(proof.get("kind") or "")
        claim_kind = "sum" if kind in ("sum", "signed_sum") else kind

        if claim_kind in CLAIM_THEOREMS:
            if claim_kind == "sum" and isinstance(proof.get("terms"), list) and isinstance(proof.get("value"), int) and not isinstance(proof.get("value"), bool):
                batch_indices.append(idx)
                batch_claims.append({"kind": "sum", "terms": proof["terms"], "value": proof["value"]})
            elif claim_kind == "cutoff" and isinstance(proof.get("cutoff"), int) and isinstance(proof.get("times"), list):
                batch_indices.append(idx)
                batch_claims.append({"kind": "cutoff", "cutoff": proof["cutoff"], "times": proof["times"]})
            elif claim_kind == "flow" and isinstance(proof.get("terms"), list) and isinstance(proof.get("unitsPerDollar"), int) and isinstance(proof.get("cents"), int):
                batch_indices.append(idx)
                batch_claims.append({"kind": "flow", "terms": proof["terms"], "unitsPerDollar": proof["unitsPerDollar"], "cents": proof["cents"]})
            elif claim_kind == "owner_count" and isinstance(proof.get("owners"), list) and isinstance(proof.get("count"), int):
                batch_indices.append(idx)
                batch_claims.append({"kind": "owner_count", "owners": proof["owners"], "count": proof["count"]})
            elif claim_kind == "route" and isinstance(proof.get("hops"), list):
                batch_indices.append(idx)
                batch_claims.append({"kind": "route", "hops": proof["hops"]})
        elif kind == "native_balance" and all(isinstance(proof.get(k), int) and not isinstance(proof.get(k), bool) for k in ("opening", "closing", "fee")):
            direct_checks.append((idx, "balance", (proof["opening"], proof["closing"], proof["fee"])))
        elif kind in ("funding", "funding_order") and all(isinstance(proof.get(k), int) and not isinstance(proof.get(k), bool) for k in ("source_slot", "target_slot")):
            direct_checks.append((idx, "funding", (proof["source_slot"], proof["target_slot"])))

    if not batch_claims and not direct_checks:
        return {"status": "no_recheckable_claims", "ok": True, "checked": 0, "verified": 0, "mismatches": [], "lean_available": True}

    results_by_idx = {}
    if batch_claims:
        batch_out = check_claims(batch_claims)
        for idx, res in zip(batch_indices, batch_out, strict=True):
            results_by_idx[idx] = res
    for idx, mode, vals in direct_checks:
        results_by_idx[idx] = check_with_lean(mode, *vals)

    unavailable = [r for r in results_by_idx.values() if r.get("status") == "unavailable"]
    if unavailable and len(unavailable) == len(results_by_idx):
        return {
            "status": "unavailable",
            "ok": True,
            "checked": 0,
            "verified": 0,
            "mismatches": [],
            "lean_available": False,
            "reason": unavailable[0].get("reason") or "Lean 4 is unavailable in this environment.",
        }

    mismatches = []
    verified_count = 0
    checked_count = 0
    for idx, res in sorted(results_by_idx.items()):
        live_status = res.get("status")
        if live_status == "unavailable":
            continue
        checked_count += 1
        claimed_status = str(proofs[idx].get("status") or "").strip().lower()
        if live_status in _FAILED_STATUSES:
            mismatches.append({"index": idx, "kind": proofs[idx].get("kind"), "claimed": claimed_status, "live": live_status})
        elif claimed_status in _VERIFIED_STATUSES and live_status not in _VERIFIED_STATUSES:
            mismatches.append({"index": idx, "kind": proofs[idx].get("kind"), "claimed": claimed_status, "live": live_status})
        elif live_status in _VERIFIED_STATUSES or (live_status == "unresolved" and claimed_status == "unresolved"):
            verified_count += 1

    return {
        "status": "verified" if not mismatches else "contradicted",
        "ok": len(mismatches) == 0,
        "checked": checked_count,
        "verified": verified_count,
        "mismatches": mismatches,
        "lean_available": True,
    }


def _verify_attestation(bundle, computed_digests):
    att = bundle.get("attestation")
    if att is None:
        return {"status": "unsigned", "ok": True, "wallet": None, "reason": "Bundle is unsigned."}
    if not isinstance(att, dict):
        return {"status": "invalid", "ok": False, "wallet": None, "reason": "Attestation must be an object."}
    if att.get("scheme") != ATTESTATION_SCHEME:
        return {"status": "invalid", "ok": False, "wallet": att.get("wallet"), "reason": "Unsupported attestation scheme."}

    wallet = str(att.get("wallet") or "").strip()
    if not valid_key(wallet, 32):
        return {"status": "invalid", "ok": False, "wallet": wallet or None, "reason": "Invalid Solana signer public key."}
    if bundle.get("author_wallet") and bundle.get("author_wallet") != wallet:
        return {"status": "invalid", "ok": False, "wallet": wallet, "reason": "Attestation wallet does not match author_wallet."}
    if Pubkey is None:
        return {"status": "unavailable", "ok": False, "wallet": wallet, "reason": "Ed25519 verification requires solders."}

    expected_msg = build_signing_message(
        computed_digests["bundle_sha256"],
        computed_digests["receipts_merkle_root"],
        bundle.get("title") or "",
        wallet,
    )
    try:
        sig_obj = _decode_signature(att.get("signature"))
        pk_obj = Pubkey.from_string(wallet)
        valid = bool(sig_obj.verify(pk_obj, expected_msg.encode("utf-8")))
    except Exception as exc:
        return {"status": "invalid", "ok": False, "wallet": wallet, "reason": str(exc)}

    if not valid:
        return {"status": "invalid", "ok": False, "wallet": wallet, "reason": "Ed25519 signature verification failed."}
    return {"status": "verified", "ok": True, "wallet": wallet, "reason": "Valid Ed25519 off-chain signature."}


def verify_bundle(bundle, *, run_lean=True):
    """Independently verify SHA-256 receipt digests, bundle hashes, Ed25519 signature, and Lean 4 proofs."""
    if not isinstance(bundle, dict) or bundle.get("schema") != SCHEMA_VERSION:
        raise ValueError(f"Expected a valid {SCHEMA_VERSION} bundle object.")
    payload_obj = bundle.get("payload")
    claimed_digests = bundle.get("digests")
    if not isinstance(payload_obj, dict) or not isinstance(claimed_digests, dict):
        raise ValueError("Bundle is missing required payload or digests fields.")

    receipts = payload_obj.get("receipts") if isinstance(payload_obj.get("receipts"), list) else []
    mismatched_ids = []
    matched = 0
    for idx, row in enumerate(receipts):
        if not isinstance(row, dict) or not isinstance(row.get("request"), dict) or not isinstance(row.get("result"), dict):
            mismatched_ids.append(f"#{idx + 1}")
            continue
        expected_hash = _sha256_obj({"request": row["request"], "result": row["result"]})
        if row.get("sha256") == expected_hash:
            matched += 1
        else:
            mismatched_ids.append(str(row.get("evidence") or f"#{idx + 1}"))

    computed_digests = _compute_digests(
        str(bundle.get("title") or ""),
        str(bundle.get("summary") or ""),
        str(bundle.get("category") or "incident"),
        payload_obj,
    )
    root_ok = claimed_digests.get("receipts_merkle_root") == computed_digests["receipts_merkle_root"]
    receipts_ok = (len(mismatched_ids) == 0) and root_ok

    digest_mismatches = [
        key for key, val in computed_digests.items()
        if claimed_digests.get(key) != val
    ]
    integrity_ok = len(digest_mismatches) == 0

    sig_check = _verify_attestation(bundle, computed_digests)
    proofs = payload_obj.get("proofs") if isinstance(payload_obj.get("proofs"), list) else []
    lean_check = _reverify_lean_proofs(proofs, run_lean=run_lean)

    signed = bundle.get("attestation") is not None
    all_ok = integrity_ok and receipts_ok and (sig_check["ok"] if signed else True) and lean_check["ok"]
    if not all_ok:
        verdict = "tampered"
    elif signed and sig_check["status"] == "verified":
        verdict = "verified"
    else:
        verdict = "verified_unsigned"

    return {
        "schema": SCHEMA_VERSION,
        "verdict": verdict,
        "verified": all_ok,
        "signed": bool(signed and sig_check["status"] == "verified"),
        "integrity": {
            "ok": integrity_ok,
            "bundle_sha256": computed_digests["bundle_sha256"],
            "claimed_sha256": claimed_digests.get("bundle_sha256"),
            "mismatched_fields": digest_mismatches,
        },
        "receipts": {
            "ok": receipts_ok,
            "matched": matched,
            "total": len(receipts),
            "mismatched_ids": mismatched_ids,
            "receipts_merkle_root": computed_digests["receipts_merkle_root"],
            "root_matched": root_ok,
        },
        "signature": sig_check,
        "lean": lean_check,
    }


def _attach_attestation(bundle, attestation):
    if attestation is None:
        return bundle
    if not isinstance(attestation, dict):
        raise ValueError("Attestation must be a JSON object.")
    wallet = str(attestation.get("wallet") or "").strip()
    if not valid_key(wallet, 32):
        raise ValueError("Provide a valid Solana signer wallet in attestation.")
    sig = attestation.get("signature")
    if not sig:
        raise ValueError("Missing Ed25519 signature in attestation.")
    updated = dict(bundle)
    updated["author_wallet"] = wallet
    updated["attestation"] = {
        "scheme": str(attestation.get("scheme") or ATTESTATION_SCHEME),
        "wallet": wallet,
        "signature": sig,
        "signed_at": str(attestation.get("signed_at") or _now()),
    }
    return updated


def publish_bundle(payload, *, owner_wallet="local", attestation=None, store=None):
    """Verify and publish a tamper-evident proof bundle to SQLite for read-only sharing."""
    if not isinstance(payload, dict):
        raise ValueError("Publish payload must be a JSON object.")
    owner = _clean_owner(owner_wallet)

    raw_att = attestation if attestation is not None else payload.get("attestation")
    if isinstance(payload.get("bundle"), dict):
        bundle = dict(payload["bundle"])
    elif payload.get("schema") == SCHEMA_VERSION:
        bundle = dict(payload)
    else:
        bundle = prepare_bundle(payload, author_wallet=owner if owner != "local" else None)["bundle"]

    bundle = _attach_attestation(bundle, raw_att)
    if owner != "local" and bundle.get("attestation") and bundle["attestation"]["wallet"] != owner:
        raise ValueError("Bundle signature wallet must match the signed-in analyst wallet.")

    bid = _sanitize_bundle_id(bundle.get("bundle_id"))
    bundle["bundle_id"] = bid

    verif = verify_bundle(bundle, run_lean=True)
    if verif["verdict"] == "tampered":
        reasons = []
        if not verif["integrity"]["ok"]:
            reasons.append("digest mismatch")
        if not verif["receipts"]["ok"]:
            reasons.append("receipt hash mismatch")
        if bundle.get("attestation") and not verif["signature"]["ok"]:
            reasons.append(verif["signature"].get("reason") or "invalid signature")
        if not verif["lean"]["ok"]:
            reasons.append("Lean 4 proof contradiction")
        raise ValueError("Proof bundle failed verification: " + "; ".join(reasons or ["tampered payload"]))

    now = str(bundle.get("created_at") or _now())
    bundle["created_at"] = now
    digests = bundle["digests"]
    payload_obj = bundle["payload"]
    effective_owner = owner if owner != "local" else (bundle.get("author_wallet") or "local")

    with closing(_connect(store)) as db, db:
        existing = db.execute("SELECT id FROM published_bundles WHERE id = ?", (bid,)).fetchone()
        if existing is not None:
            if bundle.get("attestation"):
                raise ValueError(f"Bundle {bid} already exists.")
            bid = _sanitize_bundle_id(None)
            bundle["bundle_id"] = bid
        db.execute(
            """INSERT INTO published_bundles(
                   id, owner_wallet, author_wallet, title, summary, category,
                   bundle_sha256, receipts_root, receipt_count, proof_count, signed, bundle_json, created_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                bid,
                effective_owner,
                bundle.get("author_wallet"),
                bundle["title"],
                bundle.get("summary") or "",
                bundle.get("category") or "incident",
                digests["bundle_sha256"],
                digests["receipts_merkle_root"],
                len(payload_obj.get("receipts") or []),
                len(payload_obj.get("proofs") or []),
                1 if verif["signed"] else 0,
                json.dumps(bundle, ensure_ascii=True),
                now,
            ),
        )

    return {
        "bundle": bundle,
        "verification": verif,
        "share_hash": f"#case/{bid}",
    }


def get_published_bundle(bundle_id, *, verify=True, run_lean=True, store=None):
    """Fetch a published proof bundle publicly by ID and optionally run live verification."""
    bid = _sanitize_bundle_id(bundle_id)
    with closing(_connect(store)) as db:
        row = db.execute("SELECT bundle_json FROM published_bundles WHERE id = ?", (bid,)).fetchone()
    if row is None:
        raise LookupError("Published proof bundle not found.")
    bundle = json.loads(row["bundle_json"])
    verif = verify_bundle(bundle, run_lean=run_lean) if verify else None
    return {"bundle": bundle, "verification": verif, "share_hash": f"#case/{bid}"}


def list_published_bundles(*, owner_wallet=None, limit=50, store=None):
    """List published proof bundles (all public bundles or scoped to one owner_wallet)."""
    cap = max(1, min(int(limit or 50), 100))
    owner = _clean_owner(owner_wallet) if owner_wallet is not None else None
    with closing(_connect(store)) as db:
        if owner is not None:
            rows = db.execute(
                """SELECT id, owner_wallet, author_wallet, title, summary, category,
                          bundle_sha256, receipts_root, receipt_count, proof_count, signed, created_at
                   FROM published_bundles WHERE owner_wallet = ? ORDER BY created_at DESC LIMIT ?""",
                (owner, cap),
            ).fetchall()
        else:
            rows = db.execute(
                """SELECT id, owner_wallet, author_wallet, title, summary, category,
                          bundle_sha256, receipts_root, receipt_count, proof_count, signed, created_at
                   FROM published_bundles ORDER BY created_at DESC LIMIT ?""",
                (cap,),
            ).fetchall()
    return {
        "wallet": owner,
        "bundles": [
            {
                "bundle_id": row["id"],
                "owner_wallet": row["owner_wallet"],
                "author_wallet": row["author_wallet"],
                "title": row["title"],
                "summary": row["summary"],
                "category": row["category"],
                "bundle_sha256": row["bundle_sha256"],
                "receipts_root": row["receipts_root"],
                "receipt_count": row["receipt_count"],
                "proof_count": row["proof_count"],
                "signed": bool(row["signed"]),
                "share_hash": f"#case/{row['id']}",
                "created_at": row["created_at"],
            }
            for row in rows
        ],
    }


def delete_published_bundle(bundle_id, *, owner_wallet="local", store=None):
    """Delete a published proof bundle owned by the caller."""
    owner = _clean_owner(owner_wallet)
    bid = _sanitize_bundle_id(bundle_id)
    with closing(_connect(store)) as db, db:
        cur = db.execute("DELETE FROM published_bundles WHERE id = ? AND owner_wallet = ?", (bid, owner))
        if cur.rowcount == 0:
            raise LookupError("Published proof bundle not found.")
    return {"deleted": bid, "wallet": owner}
