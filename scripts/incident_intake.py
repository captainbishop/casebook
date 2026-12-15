"""Off-chain incident intake: screenshot OCR lead extraction, social post resolution, and protocol discovery."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import NamedTemporaryFile
import time
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

from evidence import valid_key


MAX_IMAGE_BYTES = 8 * 1024 * 1024
_DEFILLAMA_CACHE = {"fetched_at": 0.0, "protocols": None}
_DEFILLAMA_TTL = 600.0

_BOILERPLATE_SOLANA_IDS = {
    "11111111111111111111111111111111",
    "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
    "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb",
    "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL",
    "ComputeBudget111111111111111111111111111111",
    "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr",
    "Memo1UhkJRfHyvLMcVucJwxXeuD728EqVDDwQDxFMNo",
    "SysvarRent111111111111111111111111111111111",
    "SysvarC1ock11111111111111111111111111111111",
    "Sysvar1nstructions1111111111111111111111111",
    "metaqbxxUerdq28cj1RbAWkYQm3ybzjb6a8bt518x1s",
    "So11111111111111111111111111111111111111112",
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",
}

_HANDLE_RE = re.compile(r"@[A-Za-z0-9_]{2,30}")
_URL_RE = re.compile(r"https?://[^\s<>\"')]+")
_SOL_TOKEN_RE = re.compile(r"\b[1-9A-HJ-NP-Za-km-z]{32,88}\b")
_EVM_ADDR_RE = re.compile(r"\b0x[0-9a-fA-F]{40}\b")
_EVM_TX_RE = re.compile(r"\b0x[0-9a-fA-F]{64}\b")
_UTC_TIME_MONTH_RE = re.compile(
    r"\b(\d{1,2}):(\d{2})\s*UTC(?:\s+on)?\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2})(?:,?\s*(\d{4}))?\b",
    re.IGNORECASE,
)
_MONTH_UTC_TIME_RE = re.compile(
    r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2})(?:,?\s*(\d{4}))?(?:\s+at)?\s+(\d{1,2}):(\d{2})\s*UTC\b",
    re.IGNORECASE,
)
_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?Z?)?)\b")
_STATUS_URL_RE = re.compile(
    r"^https?://(?:www\.|mobile\.)?(?:x\.com|twitter\.com)/([A-Za-z0-9_]{1,20})/status/(\d{5,25})(?:[/?#].*)?$",
    re.IGNORECASE,
)

_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


def _detect_image_ext(image_bytes):
    if image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if image_bytes.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if len(image_bytes) >= 12 and image_bytes[:4] == b"RIFF" and image_bytes[8:12] == b"WEBP":
        return ".webp"
    return None


def _default_get_json(url, timeout=12):
    req = Request(url, headers={"User-Agent": "Casebook/0.1", "Accept": "application/json"})
    with urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def _default_get_text(url, timeout=12):
    req = Request(url, headers={"User-Agent": "Casebook/0.1", "Accept": "text/plain,text/html,application/json"})
    with urlopen(req, timeout=timeout) as resp:
        return resp.read(512 * 1024).decode("utf-8", errors="replace")


def parse_text_leads(text, *, reference_year=None):
    """Extract handles, URLs, timestamps, candidate protocol names, and embedded on-chain seeds from text."""
    raw = str(text or "").strip()
    ref_year = reference_year or datetime.now(timezone.utc).year

    handles = list(dict.fromkeys(_HANDLE_RE.findall(raw)))
    urls = list(dict.fromkeys(_URL_RE.findall(raw)))

    timestamps = []
    around_utc_guess = None

    for m in _UTC_TIME_MONTH_RE.finditer(raw):
        hh, mm, mon, day, yr = int(m.group(1)), int(m.group(2)), m.group(3), int(m.group(4)), m.group(5)
        timestamps.append(m.group(0))
        if around_utc_guess is None and 0 <= hh <= 23 and 0 <= mm <= 59 and 1 <= day <= 31:
            year = int(yr) if yr else ref_year
            month = _MONTHS[mon[:3].lower()]
            try:
                around_utc_guess = datetime(year, month, day, hh, mm, tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            except ValueError:
                pass

    for m in _MONTH_UTC_TIME_RE.finditer(raw):
        mon, day, yr, hh, mm = m.group(1), int(m.group(2)), m.group(3), int(m.group(4)), int(m.group(5))
        if m.group(0) not in timestamps:
            timestamps.append(m.group(0))
        if around_utc_guess is None and 0 <= hh <= 23 and 0 <= mm <= 59 and 1 <= day <= 31:
            year = int(yr) if yr else ref_year
            month = _MONTHS[mon[:3].lower()]
            try:
                around_utc_guess = datetime(year, month, day, hh, mm, tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            except ValueError:
                pass

    for m in _ISO_DATE_RE.finditer(raw):
        val = m.group(1)
        if val not in timestamps:
            timestamps.append(val)
        if around_utc_guess is None and len(val) >= 16:
            around_utc_guess = val if val.endswith("Z") else val.replace(" ", "T") + "Z"

    candidate_protocols = []
    # Check first few lines for display name before @handle (common social post header)
    for line in raw.splitlines()[:4]:
        line_clean = line.strip()
        if "@" in line_clean:
            before = re.split(r"\s+@", line_clean, maxsplit=1)[0].strip(" |·•:-")
            words = [w for w in re.findall(r"[A-Za-z][A-Za-z0-9_-]{2,24}", before) if len(w) >= 3]
            if words:
                candidate = words[-1]
                if candidate.lower() not in [c.lower() for c in candidate_protocols]:
                    candidate_protocols.append(candidate)

    for h in handles:
        root = re.sub(r"(xyz|fi|hq|protocol|official|labs|dex|_io|_sol)$", "", h.lstrip("@"), flags=re.IGNORECASE)
        for cand in (h.lstrip("@"), root):
            if len(cand) >= 3 and cand.lower() not in [c.lower() for c in candidate_protocols]:
                candidate_protocols.append(cand)

    solana_addresses, solana_signatures = [], []
    for tok in _SOL_TOKEN_RE.findall(raw):
        if valid_key(tok, 64) and tok not in solana_signatures:
            solana_signatures.append(tok)
        elif valid_key(tok, 32) and tok not in _BOILERPLATE_SOLANA_IDS and tok not in solana_addresses:
            solana_addresses.append(tok)

    evm_txs = list(dict.fromkeys(_EVM_TX_RE.findall(raw)))
    evm_addresses = [a for a in dict.fromkeys(_EVM_ADDR_RE.findall(raw)) if not any(tx.startswith(a) for tx in evm_txs)]

    return {
        "handles": handles,
        "urls": urls,
        "timestamps": timestamps,
        "around_utc_guess": around_utc_guess,
        "candidate_protocols": candidate_protocols[:6],
        "solana_addresses": solana_addresses[:8],
        "solana_signatures": solana_signatures[:8],
        "evm_addresses": evm_addresses[:8],
        "evm_txs": evm_txs[:8],
    }


def _ocr_windows(img_path):
    ps_script = (
        "$ErrorActionPreference = 'Stop'; "
        "Add-Type -AssemblyName System.Runtime.WindowsRuntime; "
        "$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { "
        "$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]; "
        "Function AwaitOp($op, $t) { $asTask.MakeGenericMethod($t).Invoke($null, @($op)).GetAwaiter().GetResult() }; "
        "[Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime] | Out-Null; "
        "[Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime] | Out-Null; "
        "[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null; "
        "$f = AwaitOp ([Windows.Storage.StorageFile]::GetFileFromPathAsync($env:CB_OCR_PATH)) ([Windows.Storage.StorageFile]); "
        "$s = AwaitOp ($f.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream]); "
        "$d = AwaitOp ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($s)) ([Windows.Graphics.Imaging.BitmapDecoder]); "
        "$b = AwaitOp ($d.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap]); "
        "$e = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages(); "
        "$r = AwaitOp ($e.RecognizeAsync($b)) ([Windows.Media.Ocr.OcrResult]); "
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
        "$r.Lines | ForEach-Object { Write-Output $_.Text }"
    )
    env = {**os.environ, "CB_OCR_PATH": str(img_path)}
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=25, env=env,
    )
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "Windows OCR failed").strip())
    return "\n".join(line.strip() for line in proc.stdout.splitlines() if line.strip())


def _run_ocr(image_bytes, ext):
    if os.name == "nt":
        with NamedTemporaryFile(suffix=ext, delete=False) as tmp:
            tmp.write(image_bytes)
            tmp_path = Path(tmp.name)
        try:
            text = _ocr_windows(tmp_path)
            return "ok" if text else "empty", text
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
    tess = shutil.which("tesseract")
    if not tess:
        return "unavailable", ""
    with NamedTemporaryFile(suffix=ext, delete=False) as tmp:
        tmp.write(image_bytes)
        tmp_path = Path(tmp.name)
    try:
        proc = subprocess.run(
            [tess, str(tmp_path), "stdout"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=25,
        )
        if proc.returncode != 0:
            return "error", ""
        text = "\n".join(line.strip() for line in proc.stdout.splitlines() if line.strip())
        return "ok" if text else "empty", text
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass


def extract_image_leads(image_bytes, filename="", *, ocr_fn=None):
    """Hash an uploaded PNG/JPEG/WebP screenshot, run OCR, and extract structured incident leads."""
    if not isinstance(image_bytes, (bytes, bytearray)) or not image_bytes:
        raise ValueError("Provide non-empty image bytes.")
    raw = bytes(image_bytes)
    if len(raw) > MAX_IMAGE_BYTES:
        raise ValueError("Image exceeds 8 MB upload limit.")
    ext = _detect_image_ext(raw)
    if not ext:
        raise ValueError("Unsupported image format. Upload PNG, JPEG, or WebP.")

    digest = sha256(raw).hexdigest()
    if ocr_fn is not None:
        text = str(ocr_fn(raw, ext) or "").strip()
        ocr_status = "ok" if text else "empty"
    else:
        try:
            ocr_status, text = _run_ocr(raw, ext)
        except Exception as exc:
            ocr_status, text = "error", f"OCR error: {exc}"

    leads = parse_text_leads(text if ocr_status == "ok" else "")
    return {
        "filename": str(filename or f"screenshot{ext}"),
        "image_sha256": digest,
        "byte_length": len(raw),
        "format": ext.lstrip("."),
        "ocr_status": ocr_status,
        "ocr_text": text,
        "leads": leads,
        "corroboration_status": "unverified_screenshot_ocr",
        "caveat": "Screenshot OCR is an unverified off-chain lead; discover candidate contracts/txs and verify directly on-chain.",
    }


def fetch_social_post(url, *, fetch_json=None):
    """Fetch public post metadata/text from an X/Twitter status URL without API keys."""
    clean_url = str(url or "").strip()
    m = _STATUS_URL_RE.match(clean_url)
    if not m:
        raise ValueError("Enter a valid x.com or twitter.com status URL (e.g. https://x.com/handle/status/123...).")
    handle, tweet_id = m.group(1), m.group(2)
    getter = fetch_json or _default_get_json

    endpoints = (
        ("fxtwitter", f"https://api.fxtwitter.com/{handle}/status/{tweet_id}"),
        ("syndication", f"https://cdn.syndication.twimg.com/tweet-result?id={tweet_id}&token=a"),
        ("oembed", f"https://publish.twitter.com/oembed?url={quote(clean_url, safe='')}"),
    )
    last_err = None
    for name, endpoint in endpoints:
        try:
            payload = getter(endpoint)
        except Exception as exc:
            last_err = str(exc)
            continue
        if not isinstance(payload, dict):
            continue
        text = author = screen_name = created_at = ""
        media_urls = []
        if name == "fxtwitter" and isinstance(payload.get("tweet"), dict):
            tw = payload["tweet"]
            auth = tw.get("author") or {}
            text = str(tw.get("text") or "").strip()
            author = str(auth.get("name") or "")
            screen_name = str(auth.get("screen_name") or handle)
            created_at = str(tw.get("created_at") or "")
            for ph in ((tw.get("media") or {}).get("photos") or []):
                if isinstance(ph, dict) and ph.get("url"):
                    media_urls.append(ph["url"])
        elif name == "syndication":
            text = str(payload.get("text") or "").strip()
            user = payload.get("user") or {}
            author = str(user.get("name") or "")
            screen_name = str(user.get("screen_name") or handle)
            created_at = str(payload.get("created_at") or "")
        elif name == "oembed":
            author = str(payload.get("author_name") or "")
            screen_name = handle
            html_snippet = str(payload.get("html") or "")
            text = re.sub(r"<[^>]+>", " ", html_snippet)
            text = " ".join(text.split())
        if text:
            digest = sha256(json.dumps({"url": clean_url, "text": text}, sort_keys=True).encode()).hexdigest()
            return {
                "url": clean_url,
                "tweet_id": tweet_id,
                "author": author,
                "handle": f"@{screen_name}" if screen_name else f"@{handle}",
                "created_at": created_at,
                "text": text,
                "media_urls": media_urls[:4],
                "leads": parse_text_leads(f"{author} @{screen_name}\n{text}"),
                "source_endpoint": name,
                "record_sha256": digest,
                "corroboration_status": "unverified_social_post",
                "caveat": "Social post text is an unverified off-chain lead; corroborate claims with on-chain receipts.",
            }
    raise RuntimeError(f"Could not retrieve public post for {clean_url}: {last_err or 'no text returned'}")


def _extract_addresses_from_text(blob, source_tag, sol_out, evm_out):
    for tok in _SOL_TOKEN_RE.findall(blob or ""):
        if tok in _BOILERPLATE_SOLANA_IDS:
            continue
        if valid_key(tok, 32) and tok not in sol_out:
            sol_out[tok] = {"address": tok, "source": source_tag, "status": "offchain_candidate_requires_onchain_verification"}
    for addr in _EVM_ADDR_RE.findall(blob or ""):
        low = addr.lower()
        if low not in evm_out:
            evm_out[low] = {"address": addr, "source": source_tag, "status": "offchain_candidate_requires_onchain_verification"}


def _get_defillama_catalog(getter):
    now = time.monotonic()
    if _DEFILLAMA_CACHE["protocols"] is not None and (now - _DEFILLAMA_CACHE["fetched_at"]) < _DEFILLAMA_TTL:
        return _DEFILLAMA_CACHE["protocols"]
    data = getter("https://api.llama.fi/protocols")
    if isinstance(data, list):
        _DEFILLAMA_CACHE["protocols"] = data
        _DEFILLAMA_CACHE["fetched_at"] = now
        return data
    return []


def discover_protocol(query, *, fetch_json=None, fetch_text=None):
    """Discover candidate on-chain program/vault IDs, websites, and GitHub repos from a protocol name or handle."""
    raw_q = str(query or "").strip()
    if not raw_q:
        raise ValueError("Provide a protocol name or handle (e.g. Lavarage or @Lavaragexyz).")
    clean_q = re.sub(r"^@", "", raw_q).strip()
    root_q = re.sub(r"(xyz|fi|hq|protocol|official|labs|_sol)$", "", clean_q, flags=re.IGNORECASE).strip("_- ")
    terms = [t.lower() for t in dict.fromkeys((clean_q, root_q)) if len(t) >= 3]

    getter = fetch_json or _default_get_json
    text_getter = fetch_text or _default_get_text

    matches = []
    official_urls = []
    github_repos = []
    sol_candidates = {}
    evm_candidates = {}
    errors = []

    # 1. DefiLlama public catalog + protocol metadata + DefiLlama adapter JS
    try:
        catalog = _get_defillama_catalog(getter)
        scored = []
        for item in catalog:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "")
            slug = str(item.get("slug") or "")
            tw = str(item.get("twitter") or "")
            hay = f"{name} {slug} {tw}".lower()
            score = 0
            for t in terms:
                if slug.lower() == t or name.lower() == t or tw.lower() == clean_q.lower():
                    score += 10
                elif t in hay:
                    score += 3
            if score > 0:
                chains = item.get("chains") or []
                if "Solana" in chains:
                    score += 2
                scored.append((score, item))
        scored.sort(key=lambda pair: (-pair[0], -(pair[1].get("tvl") or 0)))
        for _, item in scored[:2]:
            slug = str(item.get("slug") or "")
            detail = item
            try:
                if slug:
                    fetched = getter(f"https://api.llama.fi/protocol/{slug}")
                    if isinstance(fetched, dict):
                        detail = {**item, **fetched}
            except Exception as exc:
                errors.append(f"defillama_detail({slug}): {exc}")
            module = str(detail.get("module") or "")
            url = str(detail.get("url") or "")
            if url and url not in official_urls:
                official_urls.append(url)
            raw_tvl = detail.get("tvl")
            tvl_latest = None
            tvl_recent = None
            if isinstance(raw_tvl, list) and raw_tvl:
                tvl_recent = raw_tvl[-7:]
                last_pt = raw_tvl[-1]
                if isinstance(last_pt, dict):
                    tvl_latest = last_pt.get("totalLiquidityUSD")
            elif isinstance(raw_tvl, (int, float)):
                tvl_latest = raw_tvl
            matches.append({
                "source": "defillama",
                "name": detail.get("name"),
                "slug": slug,
                "url": url,
                "twitter": detail.get("twitter"),
                "chains": (detail.get("chains") or [])[:8],
                "latest_tvl_usd": tvl_latest,
                "recent_tvl_7d": tvl_recent,
                "github": detail.get("github"),
                "module": module or None,
            })
            _extract_addresses_from_text(str(detail.get("address") or ""), f"defillama_meta:{slug}", sol_candidates, evm_candidates)
            if module and not module.lower().startswith("dummy"):
                mod_clean = module.lstrip("/")
                cand_urls = (
                    f"https://raw.githubusercontent.com/DefiLlama/DefiLlama-Adapters/main/projects/{mod_clean}",
                    f"https://raw.githubusercontent.com/DefiLlama/DefiLlama-Adapters/main/projects/{mod_clean}/index.js",
                )
                for raw_url in cand_urls:
                    try:
                        code = text_getter(raw_url)
                        if code:
                            _extract_addresses_from_text(code, f"defillama_adapter:{mod_clean}", sol_candidates, evm_candidates)
                            break
                    except Exception:
                        continue
    except Exception as exc:
        errors.append(f"defillama_catalog: {exc}")

    # 2. GitHub public repository search + README/IDL scan
    search_term = root_q if len(root_q) >= 3 else clean_q
    for suffix in ("+solana", ""):
        if github_repos:
            break
        try:
            gh = getter(f"https://api.github.com/search/repositories?q={quote(search_term)}{suffix}&per_page=5")
            for repo in (gh.get("items") or [])[:5]:
                full_name = str(repo.get("full_name") or "")
                branch = str(repo.get("default_branch") or "main")
                if not full_name:
                    continue
                github_repos.append({
                    "full_name": full_name,
                    "html_url": repo.get("html_url"),
                    "description": repo.get("description"),
                    "stars": repo.get("stargazers_count"),
                    "updated_at": repo.get("updated_at"),
                })
                hp = str(repo.get("homepage") or "").strip()
                if hp.startswith("http") and hp not in official_urls:
                    official_urls.append(hp)
                _extract_addresses_from_text(str(repo.get("description") or ""), f"github_desc:{full_name}", sol_candidates, evm_candidates)
                if len(github_repos) <= 3:
                    for fname in ("README.md", "Anchor.toml"):
                        try:
                            txt = text_getter(f"https://raw.githubusercontent.com/{full_name}/{branch}/{fname}")
                            if txt:
                                _extract_addresses_from_text(txt, f"github:{full_name}/{fname}", sol_candidates, evm_candidates)
                        except Exception:
                            continue
        except Exception as exc:
            errors.append(f"github_search: {exc}")

    return {
        "query": raw_q,
        "search_terms": terms,
        "matches": matches[:5],
        "official_urls": official_urls[:6],
        "github_repos": github_repos[:5],
        "candidate_solana_addresses": list(sol_candidates.values())[:15],
        "candidate_evm_addresses": list(evm_candidates.values())[:10],
        "errors": errors[:5],
        "corroboration_status": "offchain_candidate_requires_onchain_verification",
        "caveat": "Discovered URLs, repos, and addresses are off-chain candidates. Verify each candidate program or vault on-chain via program, account, or history.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_disc = sub.add_parser("discover")
    p_disc.add_argument("query")
    p_post = sub.add_parser("social")
    p_post.add_argument("url")
    p_img = sub.add_parser("image")
    p_img.add_argument("path", type=Path)
    args = parser.parse_args()
    if args.cmd == "discover":
        print(json.dumps(discover_protocol(args.query), indent=2))
    elif args.cmd == "social":
        print(json.dumps(fetch_social_post(args.url), indent=2))
    else:
        print(json.dumps(extract_image_leads(args.path.read_bytes(), args.path.name), indent=2))


if __name__ == "__main__":
    main()
