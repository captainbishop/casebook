"""Off-chain evidence locker with SHA-256 provenance and native Discord Snowflake timestamp decoding."""

import argparse
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
import re
from urllib.request import Request, urlopen
from uuid import uuid4

from cases import _connect, _now


DISCORD_EPOCH_MS = 1420070400000
SNOWFLAKE_RE = re.compile(r"^\d{17,20}$")

OSINT_PROVIDERS = {
    "discord_id": {
        "name": "Discord Snowflake",
        "category": "Identity Timestamp",
        "selectors": ["discord_id"],
        "key_env": "DISCORD_BOT_TOKEN",
        "keyless_supported": True,
        "docs": "https://discord.com/developers/docs/reference#snowflakes",
        "caveat": "Snowflake bit layout fixes UTC account creation time; off-chain identity never proves on-chain key control alone.",
    },
    "custom": {
        "name": "Analyst Off-Chain Record",
        "category": "Corroboration Locker",
        "selectors": ["username", "domain", "email", "ip", "handle"],
        "key_env": "",
        "keyless_supported": True,
        "docs": "",
        "caveat": "Store redacted summaries with SHA-256 provenance and keep off-chain leads separated from cryptographic proofs.",
    },
}

OSINT_SCHEMA = """
CREATE TABLE IF NOT EXISTS osint_records (
    id TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    selector_type TEXT NOT NULL,
    selector_value TEXT NOT NULL,
    linked_address TEXT NOT NULL DEFAULT '',
    corroboration_status TEXT NOT NULL DEFAULT 'unverified_lead',
    redacted_summary TEXT NOT NULL,
    source_url TEXT NOT NULL DEFAULT '',
    retrieved_at TEXT NOT NULL,
    record_sha256 TEXT NOT NULL
);
"""


def _connect_osint(store=None):
    db = _connect(store)
    db.executescript(OSINT_SCHEMA)
    return db


def decode_discord_snowflake(snowflake):
    """Exact bit-level Discord Snowflake decoder (zero API key required)."""
    raw = str(snowflake or "").strip()
    if not SNOWFLAKE_RE.fullmatch(raw):
        raise ValueError("Enter a valid 17-20 digit Discord Snowflake ID.")
    val = int(raw)
    timestamp_ms = (val >> 22) + DISCORD_EPOCH_MS
    created_dt = datetime.fromtimestamp(timestamp_ms / 1000.0, tz=timezone.utc)
    age_days = max(0.0, (datetime.now(timezone.utc) - created_dt).total_seconds() / 86400.0)
    return {
        "provider": "discord_id",
        "service": "Discord Snowflake",
        "status": "decoded",
        "snowflake": raw,
        "created_at_utc": created_dt.isoformat(),
        "created_unix_ms": timestamp_ms,
        "account_age_days": round(age_days, 2),
        "internal_worker_id": (val & 0x3E0000) >> 17,
        "internal_process_id": (val & 0x1F000) >> 12,
        "increment": val & 0xFFF,
        "corroboration_status": "cryptographic_timestamp_only",
        "caveat": OSINT_PROVIDERS["discord_id"]["caveat"],
    }


def _http_json(url, *, headers=None, timeout=10):
    req = Request(url, headers={"User-Agent": "Casebook/0.1", "Accept": "application/json", **(headers or {})})
    with urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def query_osint(provider, selector, *, selector_type=None, fetch_fn=None):
    pid = str(provider or "discord_id").strip().lower()
    clean = str(selector or "").strip()
    if not clean or len(clean) > 256:
        raise ValueError("Provide a non-empty selector (max 256 chars).")
    if pid == "discord_id":
        decoded = decode_discord_snowflake(clean)
        bot_auth = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
        if bot_auth:
            try:
                user = (fetch_fn or _http_json)(f"https://discord.com/api/v10/users/{clean}",
                                                headers={"Authorization": f"Bot {bot_auth}"})
                decoded["profile"] = {
                    "username": user.get("username"), "global_name": user.get("global_name"),
                    "bot": bool(user.get("bot")), "public_flags": user.get("public_flags"),
                }
                decoded["status"] = "decoded_with_profile"
            except Exception as err:
                decoded["profile_error"] = str(err)
        return decoded
    return {
        "provider": pid, "status": "manual_intake_only", "selector": clean,
        "note": "Record verified, redacted off-chain leads via the Evidence Locker.",
        "corroboration_status": "unverified_lead",
    }


def provider_catalog():
    return {"providers": [{"id": k, **v, "configured": bool(v["key_env"] and os.environ.get(v["key_env"]))}
                          for k, v in OSINT_PROVIDERS.items()]}


def save_osint_record(payload, *, store=None):
    """Persist a redacted, hash-verified off-chain observation into ~/.casebook/cases.sqlite3."""
    if not isinstance(payload, dict):
        raise ValueError("Off-chain evidence record must be a JSON object.")
    provider = str(payload.get("provider") or "custom").strip().lower()[:40]
    selector_type = str(payload.get("selector_type") or "handle").strip()[:32]
    selector_value = str(payload.get("selector_value") or "").strip()[:200]
    summary = str(payload.get("redacted_summary") or "").strip()[:2000]
    if not selector_value or not summary:
        raise ValueError("Provide both selector_value and redacted_summary.")
    status = str(payload.get("corroboration_status") or "unverified_lead").strip()
    if status not in ("unverified_lead", "corroborated_offchain", "linked_onchain_proof"):
        raise ValueError("corroboration_status must be unverified_lead, corroborated_offchain, or linked_onchain_proof.")
    linked_address = str(payload.get("linked_address") or "").strip()[:120]
    source_url = str(payload.get("source_url") or "").strip()[:500]
    now = _now()
    rid = f"offchain-{uuid4().hex[:10]}"
    digest = sha256(json.dumps({
        "provider": provider, "selector_type": selector_type, "selector_value": selector_value,
        "linked_address": linked_address, "redacted_summary": summary, "source_url": source_url,
    }, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()

    with closing(_connect_osint(store)) as db, db:
        db.execute(
            """INSERT INTO osint_records(id, provider, selector_type, selector_value, linked_address,
               corroboration_status, redacted_summary, source_url, retrieved_at, record_sha256)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (rid, provider, selector_type, selector_value, linked_address, status, summary, source_url, now, digest),
        )
    return {
        "id": rid, "provider": provider, "selector_type": selector_type, "selector_value": selector_value,
        "linked_address": linked_address, "corroboration_status": status, "redacted_summary": summary,
        "source_url": source_url, "retrieved_at": now, "record_sha256": digest,
    }


def list_osint_records(*, linked_address=None, store=None):
    with closing(_connect_osint(store)) as db:
        if linked_address:
            rows = db.execute(
                "SELECT * FROM osint_records WHERE linked_address = ? ORDER BY retrieved_at DESC LIMIT 100",
                (linked_address.strip(),),
            ).fetchall()
        else:
            rows = db.execute("SELECT * FROM osint_records ORDER BY retrieved_at DESC LIMIT 100").fetchall()
    return {"records": [dict(r) for r in rows]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snowflake")
    args = parser.parse_args()
    try:
        print(json.dumps(decode_discord_snowflake(args.snowflake), indent=2))
    except (OSError, ValueError) as err:
        parser.exit(1, f"{err}\n")
