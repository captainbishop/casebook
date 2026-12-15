"""Off-chain incident intake: screenshot OCR lead extraction, social post resolution, and protocol discovery."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime, timezone
from hashlib import sha256
from html.parser import HTMLParser
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import NamedTemporaryFile
import threading
import time
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET
import zipfile
import zlib

from evidence import valid_key


MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_DOC_BYTES = 10 * 1024 * 1024
_DEFILLAMA_CACHE = {"fetched_at": 0.0, "protocols": None}
_DEFILLAMA_LOCK = threading.Lock()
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


class _HtmlTextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self._skip = 0
        self._chunks = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() in ("script", "style", "noscript"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag.lower() in ("script", "style", "noscript") and self._skip > 0:
            self._skip -= 1
        elif tag.lower() in ("p", "div", "tr", "li", "br", "h1", "h2", "h3", "h4"):
            self._chunks.append("\n")

    def handle_data(self, data):
        if self._skip == 0 and data.strip():
            self._chunks.append(data.strip())

    def text(self):
        return "\n".join(line for line in " ".join(self._chunks).splitlines() if line.strip())


def _extract_docx_text(raw_bytes):
    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
        if "word/document.xml" not in zf.namelist():
            raise ValueError("Invalid DOCX archive (missing word/document.xml).")
        root = ET.fromstring(zf.read("word/document.xml"))
    paras = []
    for p in root.iter():
        if p.tag.endswith("}p") or p.tag == "p":
            parts = [el.text for el in p.iter() if (el.tag.endswith("}t") or el.tag == "t") and el.text]
            if parts:
                paras.append("".join(parts))
    return "\n".join(paras)


def _extract_xlsx_text(raw_bytes):
    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
        names = set(zf.namelist())
        shared = []
        if "xl/sharedStrings.xml" in names:
            sroot = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in sroot.iter():
                if si.tag.endswith("}si") or si.tag == "si":
                    shared.append("".join(t.text or "" for t in si.iter() if t.tag.endswith("}t") or t.tag == "t"))
        sheets = sorted(n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
        if not sheets:
            raise ValueError("Invalid XLSX archive (no worksheet XML found).")
        lines = []
        for sname in sheets[:4]:
            root = ET.fromstring(zf.read(sname))
            for row in root.iter():
                if not (row.tag.endswith("}row") or row.tag == "row"):
                    continue
                vals = []
                for c in row:
                    if not (c.tag.endswith("}c") or c.tag == "c"):
                        continue
                    ctype = c.attrib.get("t", "")
                    v_el = next((ch for ch in c if ch.tag.endswith("}v") or ch.tag == "v"), None)
                    if ctype == "inlineStr":
                        txt = "".join(t.text or "" for t in c.iter() if t.tag.endswith("}t") or t.tag == "t")
                        vals.append(txt)
                    elif v_el is not None and v_el.text is not None:
                        if ctype == "s":
                            idx = int(v_el.text)
                            vals.append(shared[idx] if 0 <= idx < len(shared) else v_el.text)
                        else:
                            vals.append(v_el.text)
                if any(v.strip() for v in vals):
                    lines.append(" | ".join(vals))
                if len(lines) >= 400:
                    break
    return "\n".join(lines)


def _extract_pdf_text(raw_bytes):
    try:
        from pypdf import PdfReader  # type: ignore
        reader = PdfReader(io.BytesIO(raw_bytes))
        pages = [(pg.extract_text() or "").strip() for pg in reader.pages[:40]]
        joined = "\n\n".join(p for p in pages if p)
        if joined:
            return joined
    except Exception:
        pass
    # Pure-Python fallback: decompress FlateDecode streams and extract PDF literal text operators
    chunks = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw_bytes, flags=re.S):
        blob = m.group(1)
        try:
            blob = zlib.decompress(blob)
        except Exception:
            pass
        for sm in re.finditer(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)\s*Tj|\[(.*?)\]\s*TJ", blob, flags=re.S):
            raw_txt = sm.group(1) or sm.group(2) or b""
            if sm.group(2):
                parts = re.findall(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)", raw_txt)
                raw_txt = b"".join(parts)
            cleaned = raw_txt.replace(rb"\(", b"(").replace(rb"\)", b")").replace(rb"\\", b"\\")
            decoded = cleaned.decode("latin-1", errors="ignore").strip()
            if decoded:
                chunks.append(decoded)
    if not chunks:
        # Fallback: scan ASCII printable runs (captures uncompressed PDF strings/addresses)
        runs = re.findall(rb"[ -~]{6,}", raw_bytes)
        chunks = [r.decode("ascii", errors="ignore") for r in runs[:400] if not r.startswith((b"/Type", b"endobj", b"xref"))]
    return "\n".join(chunks)


def extract_document_leads(raw_bytes, filename=""):
    """Extract text, optional graph, SHA-256 digest, and structured forensic leads from multi-format case files."""
    if not isinstance(raw_bytes, (bytes, bytearray)) or not raw_bytes:
        raise ValueError("Provide non-empty file bytes.")
    data = bytes(raw_bytes)
    if len(data) > MAX_DOC_BYTES:
        raise ValueError("Case file exceeds 10 MB upload limit.")

    fname = str(filename or "case-file.txt").strip() or "case-file.txt"
    low = fname.lower()
    ext = Path(low).suffix
    digest = sha256(data).hexdigest()

    if _detect_image_ext(data):
        img = extract_image_leads(data, filename=fname)
        return {
            "filename": fname,
            "format": img["format"],
            "file_sha256": digest,
            "byte_length": len(data),
            "summary": f"Image OCR ({img['ocr_status']})",
            "text_excerpt": (img.get("ocr_text") or "")[:3200],
            "leads": img.get("leads") or {},
            "graph": None,
            "corroboration_status": img["corroboration_status"],
        }

    text = ""
    graph = None
    summary = ""
    fmt = ext.lstrip(".") or "txt"

    if ext in (".json", ".canvas") or low.endswith(".casebook.json"):
        parsed = json.loads(data.decode("utf-8", errors="replace"))
        bundle = parsed.get("bundle") if isinstance(parsed, dict) and isinstance(parsed.get("bundle"), dict) else parsed
        payload = bundle.get("payload") if isinstance(bundle, dict) and isinstance(bundle.get("payload"), dict) else bundle
        if isinstance(payload, dict) and isinstance(payload.get("graph"), dict):
            graph = payload["graph"]
        elif isinstance(bundle, dict) and isinstance(bundle.get("graph"), dict):
            graph = bundle["graph"]
        elif isinstance(parsed, dict) and isinstance(parsed.get("nodes"), list) and isinstance(parsed.get("edges"), list):
            # Obsidian JSON Canvas v1.0 or bare graph format
            graph = {
                "nodes": [
                    {
                        "id": str(n.get("id") or f"n{i}"),
                        "label": str(n.get("label") or n.get("text") or n.get("id") or f"Node {i}")[:64],
                        "chain": str(n.get("chain") or "solana"),
                        "category": str(n.get("category") or "wallet"),
                        "x": int(n.get("x") or (60 + (i % 4) * 260)),
                        "y": int(n.get("y") or (60 + (i // 4) * 140)),
                    }
                    for i, n in enumerate(parsed.get("nodes") or []) if isinstance(n, dict)
                ],
                "edges": [
                    {
                        "id": str(e.get("id") or f"e{i}"),
                        "source": str(e.get("source") or e.get("fromNode") or ""),
                        "target": str(e.get("target") or e.get("toNode") or ""),
                        "label": str(e.get("label") or e.get("asset") or ""),
                        "asset": str(e.get("asset") or ""),
                        "chain": str(e.get("chain") or "solana"),
                    }
                    for i, e in enumerate(parsed.get("edges") or []) if isinstance(e, dict)
                ],
                "memos": [],
            }
        text = json.dumps(parsed, ensure_ascii=True)[:24000]
        nodes_n = len((graph or {}).get("nodes") or [])
        edges_n = len((graph or {}).get("edges") or [])
        receipts_n = len((payload.get("receipts") if isinstance(payload, dict) else None) or [])
        proofs_n = len((payload.get("proofs") if isinstance(payload, dict) else None) or [])
        summary = f"{nodes_n} nodes · {edges_n} edges" + (f" · {receipts_n} receipts · {proofs_n} proofs" if (receipts_n or proofs_n) else "")
    elif ext == ".docx":
        text = _extract_docx_text(data)
        summary = f"DOCX · {len(text.splitlines())} paragraphs"
    elif ext == ".xlsx":
        text = _extract_xlsx_text(data)
        summary = f"XLSX · {len(text.splitlines())} rows"
    elif ext == ".pdf" or data.startswith(b"%PDF"):
        fmt = "pdf"
        text = _extract_pdf_text(data)
        summary = f"PDF · {len(text.splitlines())} lines extracted"
    elif ext in (".html", ".htm"):
        parser = _HtmlTextExtractor()
        parser.feed(data.decode("utf-8", errors="replace"))
        text = parser.text()
        summary = f"HTML · {len(text.splitlines())} lines"
    elif ext in (".csv", ".tsv"):
        raw_str = data.decode("utf-8", errors="replace")
        delim = "\t" if ext == ".tsv" else ","
        rows = list(csv.reader(io.StringIO(raw_str), delimiter=delim))
        headers = rows[0] if rows else []
        text = "\n".join(" | ".join(r) for r in rows[:400])
        summary = f"{fmt.upper()} · {max(0, len(rows) - 1)} rows · {len(headers)} cols"
    else:
        text = data.decode("utf-8", errors="replace")
        line_n = len([ln for ln in text.splitlines() if ln.strip()])
        summary = f"{fmt.upper()} · {line_n} lines"

    leads = parse_text_leads(text[:60000])
    lead_hits = (
        len(leads.get("solana_addresses") or [])
        + len(leads.get("solana_signatures") or [])
        + len(leads.get("evm_addresses") or [])
        + len(leads.get("evm_txs") or [])
    )
    if lead_hits:
        summary = f"{summary} · {lead_hits} on-chain leads"

    return {
        "filename": fname,
        "format": fmt,
        "file_sha256": digest,
        "byte_length": len(data),
        "summary": summary,
        "text_excerpt": text[:3200].strip(),
        "leads": leads,
        "graph": graph,
        "corroboration_status": "user_supplied_case_file",
    }


def _get_defillama_catalog(getter):
    now = time.monotonic()
    with _DEFILLAMA_LOCK:
        if _DEFILLAMA_CACHE["protocols"] is not None and (now - _DEFILLAMA_CACHE["fetched_at"]) < _DEFILLAMA_TTL:
            return _DEFILLAMA_CACHE["protocols"]
    data = getter("https://api.llama.fi/protocols")
    if isinstance(data, list):
        with _DEFILLAMA_LOCK:
            _DEFILLAMA_CACHE["protocols"] = data
            _DEFILLAMA_CACHE["fetched_at"] = time.monotonic()
        return data
    return []


def warm_defillama_catalog_async():
    """Pre-warm the DefiLlama protocol catalog in a background daemon thread at server boot."""
    def _warm():
        try:
            _get_defillama_catalog(_default_get_json)
        except Exception:
            pass
    threading.Thread(target=_warm, daemon=True, name="defillama-warm").start()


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
    use_parallel = fetch_json is None and fetch_text is None

    matches = []
    official_urls = []
    github_repos = []
    sol_candidates = {}
    evm_candidates = {}
    errors = []

    def _run_defillama():
        local_matches, local_urls, local_errs = [], [], []
        local_sol, local_evm = {}, {}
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

            def _fetch_proto(item):
                slug = str(item.get("slug") or "")
                detail = item
                err_msg = None
                if slug:
                    try:
                        fetched = getter(f"https://api.llama.fi/protocol/{slug}")
                        if isinstance(fetched, dict):
                            detail = {**item, **fetched}
                    except Exception as exc:
                        err_msg = f"defillama_detail({slug}): {exc}"
                module = str(detail.get("module") or "")
                adapter_code = ""
                if module and not module.lower().startswith("dummy"):
                    mod_clean = module.lstrip("/")
                    for raw_url in (
                        f"https://raw.githubusercontent.com/DefiLlama/DefiLlama-Adapters/main/projects/{mod_clean}",
                        f"https://raw.githubusercontent.com/DefiLlama/DefiLlama-Adapters/main/projects/{mod_clean}/index.js",
                    ):
                        try:
                            code = text_getter(raw_url)
                            if code:
                                adapter_code = code
                                break
                        except Exception:
                            continue
                return slug, detail, module, adapter_code, err_msg

            top_items = [it for _, it in scored[:2]]
            if use_parallel and len(top_items) > 1:
                with ThreadPoolExecutor(max_workers=2) as pool:
                    proto_results = list(pool.map(_fetch_proto, top_items))
            else:
                proto_results = [_fetch_proto(it) for it in top_items]

            for slug, detail, module, adapter_code, err_msg in proto_results:
                if err_msg:
                    local_errs.append(err_msg)
                url = str(detail.get("url") or "")
                if url and url not in local_urls:
                    local_urls.append(url)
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
                local_matches.append({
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
                _extract_addresses_from_text(str(detail.get("address") or ""), f"defillama_meta:{slug}", local_sol, local_evm)
                if adapter_code:
                    _extract_addresses_from_text(adapter_code, f"defillama_adapter:{module.lstrip('/')}", local_sol, local_evm)
        except Exception as exc:
            local_errs.append(f"defillama_catalog: {exc}")
        return local_matches, local_urls, local_sol, local_evm, local_errs

    def _run_github():
        local_repos, local_urls, local_errs = [], [], []
        local_sol, local_evm = {}, {}
        search_term = root_q if len(root_q) >= 3 else clean_q
        raw_repos = []
        for suffix in ("+solana", ""):
            if raw_repos:
                break
            try:
                gh = getter(f"https://api.github.com/search/repositories?q={quote(search_term)}{suffix}&per_page=5")
                raw_repos = (gh.get("items") or [])[:5]
            except Exception as exc:
                local_errs.append(f"github_search: {exc}")

        readme_jobs = []
        for repo in raw_repos:
            full_name = str(repo.get("full_name") or "")
            branch = str(repo.get("default_branch") or "main")
            if not full_name:
                continue
            local_repos.append({
                "full_name": full_name,
                "html_url": repo.get("html_url"),
                "description": repo.get("description"),
                "stars": repo.get("stargazers_count"),
                "updated_at": repo.get("updated_at"),
            })
            hp = str(repo.get("homepage") or "").strip()
            if hp.startswith("http") and hp not in local_urls:
                local_urls.append(hp)
            _extract_addresses_from_text(str(repo.get("description") or ""), f"github_desc:{full_name}", local_sol, local_evm)
            if len(local_repos) <= 3:
                for fname in ("README.md", "Anchor.toml"):
                    readme_jobs.append((full_name, branch, fname))

        def _fetch_doc(job):
            fn, br, doc = job
            try:
                return fn, doc, text_getter(f"https://raw.githubusercontent.com/{fn}/{br}/{doc}") or ""
            except Exception:
                return fn, doc, ""

        if use_parallel and len(readme_jobs) > 1:
            with ThreadPoolExecutor(max_workers=4) as pool:
                docs = list(pool.map(_fetch_doc, readme_jobs))
        else:
            docs = [_fetch_doc(j) for j in readme_jobs]
        for fn, doc, txt in docs:
            if txt:
                _extract_addresses_from_text(txt, f"github:{fn}/{doc}", local_sol, local_evm)
        return local_repos, local_urls, local_sol, local_evm, local_errs

    if use_parallel:
        with ThreadPoolExecutor(max_workers=2) as pool:
            dl_fut = pool.submit(_run_defillama)
            gh_fut = pool.submit(_run_github)
            dl_m, dl_u, dl_s, dl_e, dl_err = dl_fut.result()
            gh_r, gh_u, gh_s, gh_e, gh_err = gh_fut.result()
    else:
        dl_m, dl_u, dl_s, dl_e, dl_err = _run_defillama()
        gh_r, gh_u, gh_s, gh_e, gh_err = _run_github()

    matches.extend(dl_m)
    github_repos.extend(gh_r)
    for u in dl_u + gh_u:
        if u not in official_urls:
            official_urls.append(u)
    sol_candidates.update(dl_s)
    sol_candidates.update(gh_s)
    evm_candidates.update(dl_e)
    evm_candidates.update(gh_e)
    errors.extend(dl_err + gh_err)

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
