"""Web page archive lookup & provenance helpers for Wayback Machine and archive.today."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import re
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, urlopen


TIMESTAMP_RE = re.compile(r"^\d{4,14}$")


def _validate_url(url):
    raw = str(url or "").strip()
    parsed = urlsplit(raw)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Enter a valid http:// or https:// URL.")
    return raw


def _get_json(url, timeout=12):
    req = Request(url, headers={"User-Agent": "Casebook/0.1", "Accept": "application/json"})
    with urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def _get_text(url, timeout=10, limit=65536):
    req = Request(url, headers={"User-Agent": "Casebook/0.1", "Accept": "text/html,text/plain;q=0.9"})
    with urlopen(req, timeout=timeout) as resp:
        raw = resp.read(limit)
        return resp.status, resp.geturl(), raw.decode("utf-8", errors="replace")


def wayback_lookup(url, *, timestamp=None, limit=12, fetch_json=None):
    """Query Internet Archive Wayback Machine Availability + CDX snapshot timeline."""
    clean_url = _validate_url(url)
    if timestamp is not None:
        ts = str(timestamp).strip()
        if not TIMESTAMP_RE.fullmatch(ts):
            raise ValueError("Timestamp must be 4 to 14 digits (e.g. 20261211 or 20261211221600).")
    else:
        ts = None

    fetch = fetch_json or _get_json
    avail_params = {"url": clean_url}
    if ts:
        avail_params["timestamp"] = ts
    avail_url = "https://archive.org/wayback/available?" + urlencode(avail_params)

    closest = None
    avail_error = None
    try:
        avail = fetch(avail_url)
        snap = ((avail.get("archived_snapshots") or {}).get("closest")) if isinstance(avail, dict) else None
        if isinstance(snap, dict) and snap.get("available"):
            closest = {
                "timestamp": snap.get("timestamp"),
                "status": snap.get("status"),
                "url": snap.get("url"),
            }
    except (HTTPError, URLError, OSError, ValueError) as err:
        avail_error = str(err)

    cdx_params = {
        "url": clean_url, "output": "json", "fl": "timestamp,original,mimetype,statuscode,digest,length",
        "collapse": "digest", "limit": str(min(max(int(limit), 1), 30)),
    }
    cdx_url = "https://web.archive.org/cdx/search/cdx?" + urlencode(cdx_params)
    captures = []
    cdx_error = None
    try:
        rows = fetch(cdx_url)
        if isinstance(rows, list) and len(rows) > 1:
            header = rows[0]
            for row in rows[1:]:
                rec = dict(zip(header, row))
                t = rec.get("timestamp", "")
                captures.append({
                    "timestamp": t,
                    "original": rec.get("original"),
                    "mimetype": rec.get("mimetype"),
                    "statuscode": rec.get("statuscode"),
                    "digest": rec.get("digest"),
                    "length": rec.get("length"),
                    "replay_url": f"https://web.archive.org/web/{t}/{rec.get('original') or clean_url}",
                })
    except (HTTPError, URLError, OSError, ValueError) as err:
        cdx_error = str(err)

    return {
        "service": "Wayback Machine",
        "url": clean_url,
        "requested_timestamp": ts,
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "status": "snapshots_found" if (closest or captures) else ("error" if (avail_error and cdx_error) else "no_snapshots"),
        "closest": closest,
        "captures": captures,
        "save_page_now_url": f"https://web.archive.org/save/{clean_url}",
        "index_url": f"https://web.archive.org/web/*/{clean_url}",
        "errors": [e for e in (avail_error, cdx_error) if e],
        "provenance_note": "A Wayback capture evidences page text/markup at the capture timestamp; on-chain outcomes still require finalized receipts.",
    }


def archive_today_lookup(url, *, timestamp=None, check_live=False, fetch_text=None):
    """Build archive.today / archive.ph search & submission links with explicit CAPTCHA/access provenance."""
    clean_url = _validate_url(url)
    host = urlsplit(clean_url).netloc
    ts = str(timestamp).strip() if timestamp else None
    if ts and not TIMESTAMP_RE.fullmatch(ts):
        raise ValueError("Timestamp must be 4 to 14 digits (e.g. 20261211).")

    full_index = f"https://archive.ph/{clean_url}"
    host_index = f"https://archive.ph/{host}"
    dated_lookup = f"https://archive.ph/{ts}/{clean_url}" if ts else None
    save_url = f"https://archive.ph/?run=1&url={quote(clean_url, safe='')}"

    live_status = "link_ready"
    live_note = "archive.today / archive.ph routinely serves CAPTCHA challenges to automated requests; open in browser to verify or save a snapshot."
    if check_live:
        try:
            code, final_url, body = (fetch_text or _get_text)(dated_lookup or full_index)
            lower = body.lower()
            if "captcha" in lower or "cloudflare" in lower or "complete the security check" in lower:
                live_status = "captcha_challenged"
                live_note = f"HTTP {code} returned a CAPTCHA challenge at {final_url}; snapshot contents remain unverified until opened manually."
            elif code == 200:
                live_status = "accessible"
                live_note = f"HTTP 200 returned from {final_url}."
            else:
                live_status = f"http_{code}"
        except (HTTPError, URLError, OSError) as err:
            live_status = "unavailable"
            live_note = f"Live archive.ph check failed: {err}"

    return {
        "service": "archive.today (archive.ph)",
        "url": clean_url,
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "status": live_status,
        "full_url_index": full_index,
        "host_index": host_index,
        "dated_lookup": dated_lookup,
        "save_url": save_url,
        "note": live_note,
    }


def archive_url(url, *, timestamp=None, check_archive_today=False, fetch_json=None, fetch_text=None):
    """Combined Wayback Machine + archive.today provenance lookup with deterministic record digest."""
    wb = wayback_lookup(url, timestamp=timestamp, fetch_json=fetch_json)
    at = archive_today_lookup(url, timestamp=timestamp, check_live=check_archive_today, fetch_text=fetch_text)
    payload = {"url": wb["url"], "wayback": wb, "archive_today": at}
    payload["record_sha256"] = sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return payload


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("--timestamp", help="Optional YYYYMMDD[HHMMSS] target timestamp")
    parser.add_argument("--check-archive-today", action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(archive_url(args.url, timestamp=args.timestamp, check_archive_today=args.check_archive_today), indent=2))
    except (OSError, ValueError, RuntimeError) as err:
        parser.exit(1, f"{err}\n")
