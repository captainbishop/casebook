"""Solana wallet Ed25519 challenge-response authentication and signed analyst session tokens."""

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import os
from pathlib import Path
import secrets
import threading
import time

from evidence import valid_key

try:
    from solders.pubkey import Pubkey
    from solders.signature import Signature
except ImportError:  # pragma: no cover - optional fallback if solders unavailable
    Pubkey = None
    Signature = None


CHALLENGE_TTL_SECONDS = 600
SESSION_TTL_SECONDS = 30 * 24 * 3600
MAX_PENDING_CHALLENGES = 2000

_CHALLENGE_LOCK = threading.Lock()
_CHALLENGES = {}  # nonce -> {wallet, message, expires_at}
_KEY_LOCK = threading.Lock()
_SIGNING_KEY = None


def _signing_key():
    global _SIGNING_KEY
    configured = (os.environ.get("CASEBOOK_SESSION_SECRET") or "").strip()
    if configured:
        return configured.encode("utf-8")
    with _KEY_LOCK:
        if _SIGNING_KEY is not None:
            return _SIGNING_KEY
        key_path = Path(os.environ.get("CASEBOOK_SESSION_KEY_FILE") or (Path.home() / ".casebook" / "session.key")).expanduser()
        key_path.parent.mkdir(parents=True, exist_ok=True)
        if key_path.is_file():
            raw = key_path.read_text(encoding="utf-8").strip()
            if len(raw) >= 32:
                _SIGNING_KEY = raw.encode("utf-8")
                return _SIGNING_KEY
        generated = secrets.token_hex(32)
        try:
            key_path.write_text(generated, encoding="utf-8")
        except OSError:
            pass
        _SIGNING_KEY = generated.encode("utf-8")
        return _SIGNING_KEY


def _validate_solana_wallet(wallet):
    if not isinstance(wallet, str):
        raise ValueError("Provide a valid Solana wallet public key.")
    addr = wallet.strip()
    if not valid_key(addr, 32):
        raise ValueError("Provide a valid Base58 Solana wallet public key.")
    return addr


def _prune_challenges(now):
    expired = [k for k, v in _CHALLENGES.items() if v["expires_at"] <= now]
    for k in expired:
        _CHALLENGES.pop(k, None)
    if len(_CHALLENGES) > MAX_PENDING_CHALLENGES:
        oldest = sorted(_CHALLENGES.items(), key=lambda kv: kv[1]["expires_at"])[: len(_CHALLENGES) - MAX_PENDING_CHALLENGES]
        for k, _ in oldest:
            _CHALLENGES.pop(k, None)


def create_challenge(wallet, *, domain="casebook"):
    addr = _validate_solana_wallet(wallet)
    now = time.time()
    issued_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=CHALLENGE_TTL_SECONDS)
    nonce = secrets.token_hex(16)
    message = (
        "Sign in to Casebook Analyst Workspace\n"
        f"Domain: {str(domain or 'casebook')[:120]}\n"
        f"Wallet: {addr}\n"
        f"Nonce: {nonce}\n"
        f"Issued At: {issued_at}\n"
        "Purpose: Sync your Anadu investigation history and flow canvases (off-chain signature, no gas)."
    )
    with _CHALLENGE_LOCK:
        _prune_challenges(now)
        _CHALLENGES[nonce] = {
            "wallet": addr,
            "message": message,
            "expires_at": now + CHALLENGE_TTL_SECONDS,
        }
    return {
        "wallet": addr,
        "nonce": nonce,
        "message": message,
        "expires_at": expires_at.isoformat(),
    }


def _decode_signature(sig_input):
    if Signature is None or Pubkey is None:
        raise RuntimeError("Ed25519 signature verification requires solders.")
    if isinstance(sig_input, list):
        raw = bytes(int(b) & 0xFF for b in sig_input)
        if len(raw) != 64:
            raise ValueError("Solana signature must be 64 bytes.")
        return Signature.from_bytes(raw)
    if not isinstance(sig_input, str) or not sig_input.strip():
        raise ValueError("Missing wallet signature.")
    text = sig_input.strip()
    # Try Base58 first (standard Solana encoding), then Base64, then hex
    try:
        return Signature.from_string(text)
    except Exception:
        pass
    try:
        raw = base64.b64decode(text, validate=True)
        if len(raw) == 64:
            return Signature.from_bytes(raw)
    except Exception:
        pass
    try:
        raw = bytes.fromhex(text.removeprefix("0x"))
        if len(raw) == 64:
            return Signature.from_bytes(raw)
    except Exception:
        pass
    raise ValueError("Invalid Solana signature encoding.")


def issue_session_token(wallet, *, ttl=SESSION_TTL_SECONDS):
    addr = _validate_solana_wallet(wallet)
    exp = int(time.time()) + int(ttl)
    payload = f"{addr}.{exp}"
    mac = hmac.new(_signing_key(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{mac}", datetime.fromtimestamp(exp, timezone.utc).isoformat()


def verify_session_token(token):
    if not isinstance(token, str):
        return None
    parts = token.strip().split(".")
    if len(parts) != 3:
        return None
    wallet, exp_s, mac = parts
    try:
        exp = int(exp_s)
    except ValueError:
        return None
    if exp <= int(time.time()) or not valid_key(wallet, 32):
        return None
    expected = hmac.new(_signing_key(), f"{wallet}.{exp}".encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, mac):
        return None
    return wallet


def verify_challenge(wallet, signature, nonce):
    addr = _validate_solana_wallet(wallet)
    if not isinstance(nonce, str) or not nonce.strip():
        raise ValueError("Missing sign-in nonce.")
    with _CHALLENGE_LOCK:
        entry = _CHALLENGES.pop(nonce.strip(), None)
    if not entry:
        raise ValueError("Sign-in challenge expired or already used. Please sign in again.")
    if entry["expires_at"] <= time.time():
        raise ValueError("Sign-in challenge expired. Please sign in again.")
    if entry["wallet"] != addr:
        raise ValueError("Wallet address does not match the sign-in challenge.")

    sig_obj = _decode_signature(signature)
    pk_obj = Pubkey.from_string(addr)
    if not sig_obj.verify(pk_obj, entry["message"].encode("utf-8")):
        raise ValueError("Invalid Solana Ed25519 signature.")

    token, expires_at = issue_session_token(addr)
    return {"authenticated": True, "wallet": addr, "token": token, "expires_at": expires_at}


def resolve_wallet_from_headers(headers):
    if headers is None:
        return None
    auth = (headers.get("Authorization") or "").strip()
    token = ""
    if auth.lower().startswith("bearer "):
        token = auth[7:].strip()
    elif headers.get("X-Casebook-Session"):
        token = str(headers.get("X-Casebook-Session")).strip()
    return verify_session_token(token) if token else None
