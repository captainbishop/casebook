"""Native keyless OSINT, domain/identity resolution, IP/ASN/RDAP/DNS intelligence, and local SHA-256 webpage archiver.

Works 100% natively without paid third-party OSINT API keys:
- Local webpage snapshotting with text extraction, metadata, SHA-256 digest & SQLite persistence
- IP / Domain RDAP, DNS-over-HTTPS (A/AAAA/MX/TXT/NS/CNAME), and ASN / hosting / proxy heuristics
- Identity resolution for Solana .sol domains (SNS), Ethereum .eth (ENS), GitHub public profiles, and Discord Snowflakes
"""

import argparse
import base64
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
from html.parser import HTMLParser
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4

from cases import _connect, _now
from evidence import rpc
from osint_hub import decode_discord_snowflake


SNS_PROGRAM_ID = "namesLPneVptA9Z5rqUDD9tMTWEJwofgaYwp8cawRkX"
SOL_TLD_AUTHORITY = "58PwtjSDuFHuUkYjH9BYnnQKHfwo9reZhC2zMJv9JPkx"


SNAPSHOT_SCHEMA = """
CREATE TABLE IF NOT EXISTS web_snapshots (
    id TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    final_url TEXT NOT NULL,
    http_status INTEGER NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    content_type TEXT NOT NULL DEFAULT '',
    byte_length INTEGER NOT NULL,
    raw_sha256 TEXT NOT NULL,
    text_sha256 TEXT NOT NULL,
    excerpt TEXT NOT NULL DEFAULT '',
    saved_path TEXT NOT NULL,
    captured_at TEXT NOT NULL
);
"""

HOSTING_KEYWORDS = (
    "amazon", "aws", "google", "gcp", "microsoft", "azure", "digitalocean", "hetzner", "ovh",
    "linode", "akamai", "vultr", "cloudflare", "fastly", "mullvad", "nordvpn", "proton",
    "expressvpn", "surfshark", "datacamp", "m247", "choopa", "contabo", "leaseweb", "scaleway",
    "oracle", "alibaba", "tencent", "tor", "vpn", "proxy", "hosting", "server", "cloud",
)


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self._skip = 0
        self._in_title = False
        self.title = []
        self.chunks = []

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t in ("script", "style", "noscript", "svg"):
            self._skip += 1
        elif t == "title":
            self._in_title = True

    def handle_endtag(self, tag):
        t = tag.lower()
        if t in ("script", "style", "noscript", "svg") and self._skip > 0:
            self._skip -= 1
        elif t == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._skip > 0:
            return
        text = " ".join(data.split())
        if not text:
            return
        if self._in_title:
            self.title.append(text)
        else:
            self.chunks.append(text)


def _get_json(url, *, headers=None, timeout=10):
    req = Request(url, headers={"User-Agent": "Casebook/0.1", "Accept": "application/json", **(headers or {})})
    with urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def _is_public_host(hostname):
    """Block SSRF to loopback, link-local, or private RFC1918 networks when fetching user-supplied URLs."""
    try:
        infos = socket.getaddrinfo(hostname, None)
    except OSError as err:
        raise ValueError(f"Could not resolve host '{hostname}': {err}") from None
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved:
            raise ValueError(f"Refusing to fetch non-public host {hostname} ({ip}).")
    return True


def _connect_snaps(store=None):
    db = _connect(store)
    db.executescript(SNAPSHOT_SCHEMA)
    return db


def capture_local_snapshot(url, *, store=None, snap_dir=None, fetch_raw=None):
    """Fetch a public webpage locally, compute canonical raw & extracted-text SHA-256 digests, and archive it."""
    clean = str(url or "").strip()
    parsed = urlsplit(clean)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Enter a valid public http:// or https:// URL.")
    if fetch_raw is None:
        _is_public_host(parsed.hostname or "")

    def _default_fetch(target):
        req = Request(target, headers={
            "User-Agent": "Mozilla/5.0 (compatible; CasebookArchiver/0.1)",
            "Accept": "text/html,application/xhtml+xml,text/plain,application/json;q=0.9",
        })
        with urlopen(req, timeout=12) as resp:
            raw = resp.read(2 * 1024 * 1024)
            return resp.status, resp.geturl(), resp.headers.get("Content-Type", ""), raw

    status, final_url, content_type, raw_bytes = (fetch_raw or _default_fetch)(clean)
    raw_hash = sha256(raw_bytes).hexdigest()
    decoded = raw_bytes.decode("utf-8", errors="replace")

    if "html" in content_type.lower() or "<html" in decoded[:512].lower():
        parser = _TextExtractor()
        parser.feed(decoded)
        title = " ".join(parser.title)[:240]
        clean_text = "\n".join(parser.chunks)
    else:
        title = parsed.netloc + (parsed.path or "")
        clean_text = decoded
    text_hash = sha256(clean_text.encode("utf-8")).hexdigest()
    excerpt = clean_text[:1200]

    base_dir = Path(snap_dir or os.environ.get("CASEBOOK_SNAPSHOT_DIR") or (Path.home() / ".casebook" / "snapshots")).expanduser()
    base_dir.mkdir(parents=True, exist_ok=True)
    sid = f"snap-{uuid4().hex[:10]}"
    now = _now()
    saved_file = base_dir / f"{sid}-{raw_hash[:12]}.txt"
    saved_file.write_text(
        f"# Casebook Immutable Web Snapshot\nURL: {clean}\nFinal URL: {final_url}\nCaptured UTC: {now}\n"
        f"HTTP Status: {status}\nRaw SHA-256: {raw_hash}\nText SHA-256: {text_hash}\nTitle: {title}\n\n{clean_text}\n",
        encoding="utf-8",
    )

    with closing(_connect_snaps(store)) as db, db:
        db.execute(
            """INSERT INTO web_snapshots(id, url, final_url, http_status, title, content_type, byte_length,
               raw_sha256, text_sha256, excerpt, saved_path, captured_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (sid, clean, final_url, int(status), title, content_type[:120], len(raw_bytes),
             raw_hash, text_hash, excerpt, str(saved_file), now),
        )

    return {
        "id": sid, "url": clean, "final_url": final_url, "http_status": int(status),
        "title": title, "content_type": content_type, "byte_length": len(raw_bytes),
        "raw_sha256": raw_hash, "text_sha256": text_hash, "excerpt": excerpt,
        "saved_path": str(saved_file), "captured_at": now,
        "provenance_note": "Local immutable snapshot hashes exact retrieved bytes and extracted text at capture time; verify ledger claims independently on-chain.",
    }


def list_local_snapshots(*, store=None, limit=40):
    with closing(_connect_snaps(store)) as db:
        rows = db.execute(
            "SELECT id, url, final_url, http_status, title, byte_length, raw_sha256, text_sha256, captured_at, saved_path "
            "FROM web_snapshots ORDER BY captured_at DESC LIMIT ?",
            (min(max(int(limit), 1), 100),),
        ).fetchall()
    return {"snapshots": [dict(r) for r in rows]}


def inspect_ip_or_domain(target, *, fetch_fn=None):
    """Native keyless IP / Domain intelligence: RDAP registration, DNS-over-HTTPS, reverse DNS, and hosting/VPN ASN heuristics."""
    raw = str(target or "").strip()
    if not raw or len(raw) > 253:
        raise ValueError("Enter a valid public IPv4/IPv6 address or domain name.")
    fetch = fetch_fn or _get_json

    is_ip = False
    try:
        ip_obj = ipaddress.ip_address(raw)
        if ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local:
            raise ValueError("Provide a public IP address (private/loopback IPs have no external RDAP/ASN telemetry).")
        is_ip = True
    except ValueError as err:
        if "public IP" in str(err):
            raise

    if is_ip:
        rdap = {}
        rdap_err = None
        try:
            rdap = fetch(f"https://rdap.arin.net/registry/ip/{quote(raw, safe='')}")
        except Exception:
            try:
                rdap = fetch(f"https://rdap.org/ip/{quote(raw, safe='')}")
            except Exception as err2:
                rdap_err = str(err2)

        ipinfo = {}
        try:
            ipinfo = fetch(f"https://ipinfo.io/{quote(raw, safe='')}/json")
        except Exception:
            pass

        ptr = None
        try:
            ptr = socket.gethostbyaddr(raw)[0]
        except OSError:
            pass

        org_text = " ".join(str(x or "") for x in (
            ipinfo.get("org"), ipinfo.get("hostname"), ptr, rdap.get("name"), rdap.get("type"),
        )).lower()
        infra_signals = [kw for kw in HOSTING_KEYWORDS if kw in org_text]
        classification = "datacenter_or_vpn_candidate" if infra_signals else "unclassified_or_residential"

        return {
            "kind": "ip",
            "target": raw,
            "retrieved_at": _now(),
            "ptr_hostname": ptr or ipinfo.get("hostname"),
            "asn_org": ipinfo.get("org") or rdap.get("name"),
            "country": ipinfo.get("country") or rdap.get("country"),
            "city": ipinfo.get("city"),
            "region": ipinfo.get("region"),
            "rdap_name": rdap.get("name"),
            "rdap_handle": rdap.get("handle"),
            "rdap_cidr": rdap.get("cidr0_cidrs"),
            "rdap_error": rdap_err,
            "infrastructure_classification": classification,
            "infrastructure_signals": sorted(set(infra_signals)),
            "corroboration_status": "network_telemetry_only",
            "caveat": "Native RDAP + ASN telemetry identifies hosting/cloud/VPN ranges; shared IPs or VPN exits never prove individual identity alone.",
        }

    # Domain inspection via Cloudflare DNS-over-HTTPS + RDAP
    domain = raw.lower().removeprefix("https://").removeprefix("http://").split("/")[0].strip(".")
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9\-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9\-]{0,61}[a-z0-9])?)+", domain):
        raise ValueError("Enter a valid public domain name (e.g. hylo.so) or IP address.")

    dns_records = {}
    for rtype in ("A", "AAAA", "MX", "NS", "TXT"):
        records = []
        for doh_url in (
            "https://dns.google/resolve?" + urlencode({"name": domain, "type": rtype}),
            "https://cloudflare-dns.com/dns-query?" + urlencode({"name": domain, "type": rtype}),
        ):
            try:
                ans = fetch(doh_url, headers={"Accept": "application/dns-json"})
                records = [r.get("data") for r in (ans.get("Answer") or []) if r.get("data")]
                if records:
                    break
            except Exception:
                continue
        dns_records[rtype] = records

    rdap = {}
    rdap_events = {}
    try:
        rdap = fetch(f"https://rdap.org/domain/{quote(domain, safe='')}")
        for ev in rdap.get("events") or []:
            if ev.get("eventAction") and ev.get("eventDate"):
                rdap_events[ev["eventAction"]] = ev["eventDate"]
    except Exception:
        pass

    return {
        "kind": "domain",
        "target": domain,
        "retrieved_at": _now(),
        "dns": dns_records,
        "rdap_handle": rdap.get("handle"),
        "rdap_status": rdap.get("status") or [],
        "rdap_events": rdap_events,
        "nameservers": [ns.get("ldhName") for ns in (rdap.get("nameservers") or []) if ns.get("ldhName")],
        "corroboration_status": "public_dns_rdap_record",
        "caveat": "DNS and RDAP reflect current public registry state; pair with Wayback Machine or local snapshots for historical state.",
    }


def resolve_identity(query_str, *, kind="auto", fetch_fn=None):
    """Native keyless identity resolver for .sol (SNS), .eth (ENS), GitHub handles, and Discord Snowflakes."""
    raw = str(query_str or "").strip()
    if not raw:
        raise ValueError("Enter a .sol domain, .eth ENS name, GitHub handle, or Discord Snowflake ID.")
    fetch = fetch_fn or _get_json
    k = (kind or "auto").strip().lower()

    if k == "discord_id" or (k == "auto" and re.fullmatch(r"\d{17,20}", raw)):
        return decode_discord_snowflake(raw)

    if k == "sns" or (k == "auto" and raw.lower().endswith(".sol")):
        name = raw.lower().removesuffix(".sol")
        try:
            from solders.pubkey import Pubkey
            hashed = sha256(b"SPL Name Service" + name.encode("utf-8")).digest()
            pda, _ = Pubkey.find_program_address(
                [hashed, bytes(Pubkey.default()), bytes(Pubkey.from_string(SOL_TLD_AUTHORITY))],
                Pubkey.from_string(SNS_PROGRAM_ID),
            )
            pda_str = str(pda)
            res = rpc("getAccountInfo", [pda_str, {"encoding": "base64", "commitment": "finalized"}])
            val = res.get("value")
            slot = (res.get("context") or {}).get("slot")
            if not val:
                return {"kind": "sns_domain", "domain": name + ".sol", "pda": pda_str,
                        "status": "not_found", "solana_owner": None, "observed_slot": slot, "retrieved_at": _now()}
            raw_bytes = base64.b64decode(val["data"][0])
            owner = str(Pubkey.from_bytes(raw_bytes[32:64])) if len(raw_bytes) >= 64 else None
            return {
                "kind": "sns_domain", "domain": name + ".sol", "pda": pda_str,
                "status": "resolved" if owner else "not_found",
                "solana_owner": owner, "observed_slot": slot,
                "source": f"https://explorer.solana.com/address/{pda_str}",
                "retrieved_at": _now(),
                "caveat": "Resolved directly from on-chain Solana Name Service NameRegistryState PDA at finalized slot (zero proxy).",
            }
        except Exception as err:
            return {"kind": "sns_domain", "domain": name + ".sol", "status": "error", "error": str(err)}

    if k == "ens" or (k == "auto" and raw.lower().endswith(".eth")):
        name = raw.lower()
        url = f"https://api.ensideas.com/ens/resolve/{quote(name, safe='')}"
        try:
            data = fetch(url)
            addr = data.get("address") if isinstance(data, dict) else None
            return {
                "kind": "ens_domain", "domain": name,
                "status": "resolved" if addr else "not_found",
                "ethereum_address": addr, "display_name": data.get("displayName"),
                "avatar": data.get("avatar"), "source": url, "retrieved_at": _now(),
                "caveat": "ENS resolution reflects current resolver record; confirm historical transfers on Ethereum RPC.",
            }
        except Exception as err:
            return {"kind": "ens_domain", "domain": name, "status": "error", "error": str(err), "source": url}

    # GitHub public developer / protocol handle lookup
    handle = raw.lstrip("@")
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9\-]{0,38})", handle):
        raise ValueError("Unsupported identifier. Supply a .sol name, .eth name, Discord Snowflake, or GitHub handle.")
    url = f"https://api.github.com/users/{quote(handle, safe='')}"
    try:
        user = fetch(url)
        return {
            "kind": "github_profile", "handle": user.get("login") or handle, "status": "resolved",
            "name": user.get("name"), "bio": user.get("bio"), "company": user.get("company"),
            "blog": user.get("blog"), "twitter_username": user.get("twitter_username"),
            "public_repos": user.get("public_repos"), "followers": user.get("followers"),
            "created_at": user.get("created_at"), "updated_at": user.get("updated_at"),
            "profile_url": user.get("html_url"), "source": url, "retrieved_at": _now(),
            "corroboration_status": "public_profile_lead",
            "caveat": "GitHub profile fields are self-declared; never equate handle reuse with cryptographic key control without signed proof.",
        }
    except HTTPError as err:
        return {"kind": "github_profile", "handle": handle, "status": "not_found" if err.code == 404 else "error",
                "error": f"HTTP {err.code}", "source": url}
    except Exception as err:
        return {"kind": "github_profile", "handle": handle, "status": "error", "error": str(err), "source": url}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_snap = sub.add_parser("snapshot")
    p_snap.add_argument("url")
    p_net = sub.add_parser("net")
    p_net.add_argument("target")
    p_id = sub.add_parser("identity")
    p_id.add_argument("query")
    p_id.add_argument("--kind", default="auto")
    args = parser.parse_args()
    try:
        if args.cmd == "snapshot":
            print(json.dumps(capture_local_snapshot(args.url), indent=2))
        elif args.cmd == "net":
            print(json.dumps(inspect_ip_or_domain(args.target), indent=2))
        else:
            print(json.dumps(resolve_identity(args.query, kind=args.kind), indent=2))
    except (OSError, ValueError, RuntimeError) as err:
        parser.exit(1, f"{err}\n")
