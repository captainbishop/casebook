"""Run the Casebook prototype and its read-only APIs on localhost."""

import argparse
from collections import defaultdict
import gzip
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import shutil
from sqlite3 import Error as SQLiteError
import threading
import time
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit

from anadu_chat import (
    backend_status as anadu_backend_status,
    investigate as anadu_investigate,
    warmup_remote_engine as anadu_warmup_remote,
)
from attribution import attribute_address, lookup_entity_fast
from bridge_agg import aggregate_bridge
from cases import (
    check_watchlist, claim_local_threads, claim_local_workspace, delete_case, delete_label, delete_thread, delete_watch,
    get_case, get_profile, get_thread, get_workspace_summary, list_cases, list_labels, list_threads, list_watchlists,
    pin_case_item, save_case, save_thread, upsert_label, upsert_profile, upsert_watch,
)
from wallet_auth import create_challenge, resolve_wallet_from_headers, verify_challenge
from cctp import pair_bridge
from clustering import analyze_cluster
from evidence import ROOT, recent_funding
from exploit_scorecard import score_exploit
from graph_engine import auto_trace, build_hylo_case, expand_node_graph, export_mermaid, export_obsidian_canvas
from impersonator import inspect_view_as, simulate_solana_tx
from inscribe_agent import broadcast_signed_memo_tx, build_inscription_manifest, build_unsigned_memo_tx, verify_onchain_inscription
from incident_intake import (
    discover_protocol,
    extract_document_leads,
    extract_image_leads,
    fetch_social_post,
    warm_defillama_catalog_async,
)
from launch_cohorts import launch_cohorts
from market import address_activity
from monitor import DAEMON as MONITOR_DAEMON, delete_monitor, list_alerts, list_monitors, poll_monitors, upsert_monitor
from multichain import inspect_multichain
from native_osint import capture_local_snapshot, inspect_ip_or_domain, list_local_snapshots, resolve_identity
from network_pulse import get_network_pulse, warm_network_pulse_async
from osint_hub import list_osint_records, provider_catalog, query_osint, save_osint_record
from pnl_engine import compute_pnl, export_pnl_csv
from portfolio import coingecko_token_intel, portfolio
from programs import inspect_program, read_build_registry
from proof_bundle import (
    delete_published_bundle, get_published_bundle, list_published_bundles,
    prepare_bundle, publish_bundle, verify_bundle,
)
from report_gen import build_investigation_report
from solana_accounts import inspect_account
from solana_trace import trace_transaction
from sql_studio import list_presets as sql_presets, query_dune, run_local_sql
from trench_scan import trench_scan_mint
from verification import check_funding_timing, inspect_receipt
from web_archive import archive_url
from workflow import review
from wallet import kamino_positions, wallet_history, wallet_history_window
from wallet_archive import wallet_archive
from wallet_feed import build_multi_wallet_feed


def load_local_dotenv():
    """Load key=value pairs from repo-local .env (gitignored) without overriding explicit shell env vars."""
    env_file = ROOT / ".env"
    if not env_file.is_file():
        return
    try:
        for raw_line in env_file.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and value and not os.environ.get(key):
                os.environ[key] = value
    except OSError:
        pass


load_local_dotenv()

_RATE_LOCK = threading.Lock()
_RATE_BUCKETS = defaultdict(list)


def _allow_anadu_request(client_ip, *, is_public):
    """Per-IP sliding-window rate limit for public hosted deployments (prevents bots burning remote GPU credits)."""
    if not is_public:
        return True
    limit = max(1, int(os.environ.get("CASEBOOK_ANADU_RPM") or 8))
    now = time.monotonic()
    with _RATE_LOCK:
        bucket = [t for t in _RATE_BUCKETS[client_ip] if now - t < 60.0]
        if len(bucket) >= limit:
            _RATE_BUCKETS[client_ip] = bucket
            return False
        bucket.append(now)
        _RATE_BUCKETS[client_ip] = bucket
        return True


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / "web"), **kwargs)

    def end_headers(self):
        # Ensure static HTML/CSS/JS revalidate immediately after deploys (prevents stale UI cache on Railway/local)
        existing = {line.split(b":", 1)[0].strip().lower() for line in getattr(self, "_headers_buffer", []) if b":" in line}
        if b"cache-control" not in existing:
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def _is_public_bind(self):
        return self.server.server_address[0] not in ("127.0.0.1", "localhost", "::1")

    def _host_allowed(self):
        host = (self.headers.get("Host") or "").strip()
        if not host:
            return False
        if not self._is_public_bind():
            port = self.server.server_port
            return host in {f"127.0.0.1:{port}", f"localhost:{port}"}
        allowed = (os.environ.get("CASEBOOK_ALLOWED_HOSTS") or "").strip()
        if allowed:
            hostname = host.split(":", 1)[0].lower()
            allowed_set = {h.strip().lower() for h in allowed.split(",") if h.strip()}
            return host.lower() in allowed_set or hostname in allowed_set
        return True

    def _client_ip(self):
        fwd = (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        return fwd or (self.client_address[0] if self.client_address else "unknown")

    def json_response(self, data, status=200):
        body = json.dumps(data, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlsplit(self.path)
        if path.path == "/healthz":
            return self.json_response({"ok": True})
        if not self._host_allowed():
            return self.json_response({"error": "Open Casebook through its configured host URL."}, 400)
        if not path.path.startswith("/api/"):
            return super().do_GET()
        try:
            query = {key: values[0] for key, values in parse_qs(path.query, max_num_fields=6).items()}
            if path.path == "/api/status":
                lean_bin = shutil.which(os.environ.get("CASEBOOK_LEAN") or "lean")
                cg_mode = "pro" if os.environ.get("COINGECKO_PRO_API_KEY") else (
                    "demo" if os.environ.get("COINGECKO_DEMO_API_KEY") else "public"
                )
                data = {
                    "network": "Solana mainnet",
                    "lean_available": lean_bin is not None,
                    "coingecko_pro": bool(os.environ.get("COINGECKO_PRO_API_KEY")),
                    "coingecko_mode": cg_mode,
                    "custom_rpc": bool(os.environ.get("CASEBOOK_SOLANA_RPC")),
                    "anadu": anadu_backend_status(),
                }
            elif path.path == "/api/network/pulse":
                data = get_network_pulse(force=query.get("refresh") == "1")
            elif path.path == "/api/anadu-warmup":
                data = anadu_warmup_remote()
            elif path.path == "/api/replay":
                data = review(query.get("market", "Spot"))
            elif path.path == "/api/activity":
                through = int(query["through"]) if "through" in query else None
                with gzip.open(ROOT / "model" / "fills.json.gz", "rt", encoding="utf-8") as stream:
                    data = address_activity(json.load(stream), query.get("address", ""), through)
            elif path.path == "/api/receipt":
                data = inspect_receipt(query.get("signature", ""))
            elif path.path == "/api/funding":
                data = recent_funding(query.get("address", ""), int(query.get("depth", "2")), query.get("before"))
            elif path.path == "/api/funding-timing":
                data = check_funding_timing(query.get("source", ""), query.get("target", ""))
            elif path.path == "/api/wallet-history":
                if query.get("around_utc"):
                    data = wallet_history_window(
                        query.get("address", ""),
                        query["around_utc"],
                        window_minutes=int(query.get("window_minutes", "90") or "90"),
                    )
                else:
                    data = wallet_history(query.get("address", ""), query.get("before"), query.get("until"))
            elif path.path == "/api/incident/protocol":
                data = discover_protocol(query.get("query", ""))
            elif path.path == "/api/incident/social":
                data = fetch_social_post(query.get("url", ""))
            elif path.path == "/api/positions":
                data = kamino_positions(query.get("address", ""))
            elif path.path == "/api/portfolio":
                data = portfolio(query.get("address", ""), quote_limit=int(query.get("quote_limit", "60")),
                                 analytics=query.get("analytics") == "true")
            elif path.path == "/api/address-archive":
                pages = min(max(int(query.get("pages", "0")), 0), 10)
                receipts = min(max(int(query.get("receipts", "0")), 0), 30)
                data = wallet_archive(query.get("address", ""), pages=pages, receipts=receipts,
                                      offset=int(query.get("offset", "0")))
            elif path.path == "/api/attribution":
                addr = (query.get("address") or "").strip()
                if addr.startswith("0x") and len(addr) == 42:
                    ent = lookup_entity_fast(addr)
                    data = {
                        "address": addr,
                        "chain": "evm",
                        "status": "matched" if ent else "unlabeled",
                        "entity": ent,
                    }
                else:
                    data = attribute_address(addr)
            elif path.path == "/api/entity":
                addr = (query.get("address") or "").strip()
                if not addr:
                    raise ValueError("Supply an address to inspect.")
                ent = lookup_entity_fast(addr)
                data = {"address": addr, "matched": bool(ent), "entity": ent}
            elif path.path == "/api/coingecko/token":
                data = coingecko_token_intel(query.get("mint", ""))
            elif path.path == "/api/trench-scan":
                data = trench_scan_mint(
                    query.get("mint", ""),
                    time_budget_s=min(max(float(query.get("budget", "14") or "14"), 4.0), 22.0),
                )
            elif path.path == "/api/agent/inscription-manifest":
                data = build_inscription_manifest(
                    adapter_sha256=(query.get("adapter_sha256") or "").strip() or None,
                    adapter_size_mb=float(query.get("adapter_mb", "180") or "180"),
                )
            elif path.path == "/api/agent/inscription-verify":
                data = verify_onchain_inscription(query.get("signatures") or query.get("signature") or "")
            elif path.path == "/api/bridge":
                blocks = None
                if "first" in query or "last" in query:
                    if not {"first", "last"} <= query.keys():
                        raise ValueError("Supply both destination block bounds.")
                    blocks = (int(query["first"]), int(query["last"]))
                data = pair_bridge(query.get("signature", ""), destination=query.get("destination"), blocks=blocks)
            elif path.path == "/api/launch":
                data = launch_cohorts(query.get("mint", ""), query.get("anchor", ""),
                                      before=query.get("before"), slots=int(query.get("slots", "64")))
            elif path.path == "/api/program":
                data = inspect_program(query.get("program", ""), source_lookup=read_build_registry)
            elif path.path == "/api/account":
                data = inspect_account(query.get("address", ""))
            elif path.path == "/api/trace":
                data = trace_transaction(query.get("signature", ""), query.get("program"))
            elif path.path == "/api/cases":
                owner = resolve_wallet_from_headers(self.headers) or "local"
                data = list_cases(owner_wallet=owner)
            elif path.path == "/api/cases/hylo":
                data = build_hylo_case()
            elif path.path.startswith("/api/cases/"):
                owner = resolve_wallet_from_headers(self.headers) or "local"
                data = get_case(path.path.removeprefix("/api/cases/"), owner_wallet=owner)
            elif path.path == "/api/labels":
                owner = resolve_wallet_from_headers(self.headers) or "local"
                data = list_labels(owner_wallet=owner)
            elif path.path == "/api/watchlists":
                owner = resolve_wallet_from_headers(self.headers) or "local"
                data = list_watchlists(owner_wallet=owner)
            elif path.path == "/api/watchlists/check":
                owner = resolve_wallet_from_headers(self.headers) or "local"
                data = check_watchlist(address=query.get("address"), owner_wallet=owner)
            elif path.path == "/api/workspace":
                owner = resolve_wallet_from_headers(self.headers) or "local"
                data = get_workspace_summary(owner_wallet=owner)
            elif path.path == "/api/profile":
                owner = resolve_wallet_from_headers(self.headers) or "local"
                data = get_profile(owner_wallet=owner)
            elif path.path == "/api/multichain":
                data = inspect_multichain(query.get("q", ""), query.get("chain"))
            elif path.path == "/api/bridge-agg":
                blocks = None
                if "first" in query or "last" in query:
                    if not {"first", "last"} <= query.keys():
                        raise ValueError("Supply both destination block bounds.")
                    blocks = (int(query["first"]), int(query["last"]))
                data = aggregate_bridge(
                    query.get("tx", ""), protocol=query.get("protocol", "auto"),
                    destination=query.get("destination"), blocks=blocks,
                )
            elif path.path == "/api/pnl":
                report = compute_pnl(query.get("address", ""), method=query.get("method", "fifo"))
                if query.get("format") == "csv":
                    csv_bytes = export_pnl_csv(report).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/csv; charset=utf-8")
                    self.send_header("Content-Length", str(len(csv_bytes)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(csv_bytes)
                    return
                data = report
            elif path.path == "/api/impersonator":
                data = inspect_view_as(query.get("address", ""), chain=query.get("chain"))
            elif path.path == "/api/web-archive":
                data = archive_url(
                    query.get("url", ""), timestamp=query.get("timestamp"),
                    check_archive_today=query.get("check_archive_today") == "true",
                )
            elif path.path == "/api/sql/presets":
                data = sql_presets()
            elif path.path == "/api/dune":
                data = query_dune(query.get("query_id", ""), limit=int(query.get("limit", "100")))
            elif path.path == "/api/osint/providers":
                data = provider_catalog()
            elif path.path == "/api/osint/query":
                data = query_osint(
                    query.get("provider", ""), query.get("selector", ""),
                    selector_type=query.get("type"),
                )
            elif path.path == "/api/osint/records":
                data = list_osint_records(linked_address=query.get("address"))
            elif path.path == "/api/native-osint/net":
                data = inspect_ip_or_domain(query.get("target", ""))
            elif path.path == "/api/native-osint/identity":
                data = resolve_identity(query.get("q", ""), kind=query.get("kind", "auto"))
            elif path.path == "/api/native-osint/snapshots":
                data = list_local_snapshots()
            elif path.path == "/api/feed":
                raw_addrs = [a.strip() for a in (query.get("addresses") or "").split(",") if a.strip()]
                data = build_multi_wallet_feed(
                    raw_addrs or None,
                    list_name=query.get("list_name"),
                    action_filter=query.get("action", "all"),
                    min_sol=float(query.get("min_sol", "0") or "0"),
                )
            elif path.path == "/api/cluster":
                data = analyze_cluster(
                    query.get("addresses", ""),
                    min_confidence=float(query.get("min_confidence", "0.45") or "0.45"),
                )
            elif path.path == "/api/exploit-scorecard":
                data = score_exploit(query.get("signatures", ""))
            elif path.path == "/api/monitors":
                data = {**list_monitors(), "daemon": MONITOR_DAEMON.status()}
            elif path.path == "/api/monitors/alerts":
                data = list_alerts(limit=int(query.get("limit", "50")))
            elif path.path == "/api/auth/me":
                wallet = resolve_wallet_from_headers(self.headers)
                data = {"authenticated": bool(wallet), "wallet": wallet}
            elif path.path == "/api/threads":
                owner = resolve_wallet_from_headers(self.headers) or "local"
                data = list_threads(owner_wallet=owner, limit=int(query.get("limit", "50")))
            elif path.path.startswith("/api/threads/"):
                owner = resolve_wallet_from_headers(self.headers) or "local"
                tid = path.path.removeprefix("/api/threads/")
                data = get_thread(tid, owner_wallet=owner)
            elif path.path == "/api/bundles":
                mine = query.get("mine", "0") == "1"
                owner = (resolve_wallet_from_headers(self.headers) or "local") if mine else None
                data = list_published_bundles(owner_wallet=owner, limit=int(query.get("limit", "50")))
            elif path.path.startswith("/api/bundles/"):
                bid = path.path.removeprefix("/api/bundles/")
                data = get_published_bundle(bid, verify=True, run_lean=(query.get("lean", "1") != "0"))
            else:
                return self.json_response({"error": "Unknown endpoint."}, 404)
        except ValueError as error:
            return self.json_response({"error": str(error)}, 400)
        except (KeyError, IndexError, TypeError):
            return self.json_response({"error": "An evidence provider returned an unexpected response."}, 502)
        except LookupError as error:
            return self.json_response({"error": str(error)}, 404)
        except (RuntimeError, URLError, TimeoutError, SQLiteError) as error:
            return self.json_response({"error": str(error)}, 502)
        self.json_response(data)

    def _read_json_body(self, limit=512 * 1024):
        length = int(self.headers.get("Content-Length", "0"))
        if not 0 < length <= limit:
            raise ValueError(f"Request body must be between 1 and {limit} bytes.")
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(body, dict):
            raise ValueError("Expected a JSON object.")
        return body

    def do_POST(self):
        if not self._host_allowed():
            return self.json_response({"error": "Open Casebook through its configured host URL."}, 400)
        path = urlsplit(self.path)
        if path.path in ("/api/anadu-stream", "/api/anadu-chat") and not _allow_anadu_request(
            self._client_ip(), is_public=self._is_public_bind()
        ):
            return self.json_response({"error": "Rate limit reached for Anadu requests. Wait a minute and try again."}, 429)
        try:
            if path.path in ("/api/anadu-intake-image", "/api/anadu-intake-file"):
                body_limit = 14 * 1024 * 1024
            elif path.path.startswith("/api/threads") or path.path.startswith("/api/bundles"):
                body_limit = 2 * 1024 * 1024
            else:
                body_limit = 512 * 1024
            body = self._read_json_body(limit=body_limit)
            if path.path in ("/api/anadu-intake-image", "/api/anadu-intake-file"):
                import base64
                raw_b64 = str(body.get("data_url") or body.get("file_base64") or body.get("image_base64") or "").strip()
                if "," in raw_b64 and raw_b64.startswith("data:"):
                    raw_b64 = raw_b64.split(",", 1)[1]
                try:
                    raw_bytes = base64.b64decode(raw_b64, validate=True)
                except ValueError:
                    return self.json_response({"error": "Invalid base64 file payload."}, 400)
                if path.path == "/api/anadu-intake-image":
                    data = extract_image_leads(raw_bytes, filename=str(body.get("filename") or ""))
                else:
                    data = extract_document_leads(raw_bytes, filename=str(body.get("filename") or ""))
                return self.json_response(data)
            if path.path == "/api/anadu-stream":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("X-Accel-Buffering", "no")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()

                write_lock = threading.Lock()
                stop_ping = threading.Event()

                def _send_sse(ev_dict):
                    chunk = f"data: {json.dumps(ev_dict, ensure_ascii=True, allow_nan=False)}\n\n".encode("utf-8")
                    with write_lock:
                        self.wfile.write(chunk)
                        self.wfile.flush()

                def _keepalive():
                    while not stop_ping.wait(12.0):
                        try:
                            with write_lock:
                                self.wfile.write(b": ping\n\n")
                                self.wfile.flush()
                        except OSError:
                            break

                threading.Thread(target=_keepalive, daemon=True, name="sse-ping").start()
                try:
                    final = anadu_investigate(
                        body.get("question", ""), body.get("seed"),
                        history=body.get("history"),
                        deep=bool(body.get("deep")), on_event=_send_sse,
                        image_leads=body.get("image_leads"),
                    )
                    _send_sse({"type": "done", "result": final})
                except Exception as stream_err:
                    try:
                        _send_sse({"type": "error", "error": str(stream_err)})
                    except OSError:
                        pass
                finally:
                    stop_ping.set()
                return
            if path.path == "/api/anadu-chat":
                data = anadu_investigate(body.get("question", ""), body.get("seed"),
                                         history=body.get("history"), deep=bool(body.get("deep")),
                                         image_leads=body.get("image_leads"))
            elif path.path == "/api/anadu-report":
                data = build_investigation_report(
                    body.get("question", ""), body.get("answer", ""),
                    body.get("observations") or [],
                    assembled_case=body.get("assembled_case"),
                    proofs=body.get("proofs"),
                    model=body.get("model"),
                    messages=body.get("messages"),
                )
            elif path.path == "/api/cases":
                owner = resolve_wallet_from_headers(self.headers) or "local"
                data = save_case(body, owner_wallet=owner)
            elif path.path == "/api/auth/challenge":
                host = (self.headers.get("Host") or "casebook").split(":")[0]
                data = create_challenge(body.get("wallet", ""), domain=host)
            elif path.path == "/api/auth/verify":
                data = verify_challenge(body.get("wallet", ""), body.get("signature", ""), body.get("nonce", ""))
            elif path.path == "/api/threads":
                owner = resolve_wallet_from_headers(self.headers) or "local"
                data = save_thread(body, owner_wallet=owner)
            elif path.path == "/api/threads/claim":
                owner = resolve_wallet_from_headers(self.headers)
                if not owner:
                    return self.json_response({"error": "Connect and sign in with a Solana wallet first."}, 401)
                data = claim_local_threads(owner, thread_ids=body.get("thread_ids"))
            elif path.path == "/api/workspace/claim":
                owner = resolve_wallet_from_headers(self.headers)
                if not owner:
                    return self.json_response({"error": "Connect and sign in with a Solana wallet first."}, 401)
                data = claim_local_workspace(owner)
            elif path.path == "/api/profile":
                owner = resolve_wallet_from_headers(self.headers) or "local"
                data = upsert_profile(body, owner_wallet=owner)
            elif path.path == "/api/bundles/prepare":
                owner = resolve_wallet_from_headers(self.headers)
                data = prepare_bundle(body, author_wallet=body.get("author_wallet") or owner)
            elif path.path == "/api/bundles":
                owner = resolve_wallet_from_headers(self.headers) or "local"
                data = publish_bundle(body, owner_wallet=owner, attestation=body.get("attestation"))
            elif path.path == "/api/bundles/verify":
                if body.get("bundle_id"):
                    data = get_published_bundle(body["bundle_id"], verify=True, run_lean=True)
                else:
                    bundle_obj = body.get("bundle") if isinstance(body.get("bundle"), dict) else body
                    data = {"verification": verify_bundle(bundle_obj, run_lean=True), "bundle": bundle_obj}
            elif path.path.startswith("/api/cases/") and path.path.endswith("/pin"):
                owner = resolve_wallet_from_headers(self.headers) or "local"
                cid = path.path.removeprefix("/api/cases/").removesuffix("/pin")
                data = pin_case_item(cid, body, owner_wallet=owner)
            elif path.path == "/api/labels":
                owner = resolve_wallet_from_headers(self.headers) or "local"
                data = upsert_label(
                    body.get("address", ""), body.get("name", ""),
                    category=body.get("category", "custom"), color=body.get("color", "#38bdf8"),
                    note=body.get("note", ""), owner_wallet=owner,
                )
            elif path.path == "/api/watchlists":
                owner = resolve_wallet_from_headers(self.headers) or "local"
                data = upsert_watch(
                    body.get("address", ""), label=body.get("label", ""),
                    list_name=body.get("list_name", "Default"), min_sol=body.get("min_sol", 0),
                    owner_wallet=owner,
                )
            elif path.path == "/api/sql/run":
                data = run_local_sql(body.get("sql", ""), limit=int(body.get("limit", 200)))
            elif path.path == "/api/osint/records":
                data = save_osint_record(body)
            elif path.path == "/api/simulate":
                data = simulate_solana_tx(body.get("tx_base64", ""))
            elif path.path == "/api/agent/inscription-tx":
                owner = resolve_wallet_from_headers(self.headers)
                data = build_unsigned_memo_tx(body.get("payer") or owner or "", body.get("memo_utf8", ""))
            elif path.path == "/api/agent/inscription-broadcast":
                data = broadcast_signed_memo_tx(body.get("signed_tx_base64", ""))
            elif path.path == "/api/graph/expand":
                data = expand_node_graph(
                    body.get("address", ""), chain=body.get("chain", "solana"),
                    direction=body.get("direction", "both"), min_amount=body.get("min_amount", 0),
                    asset=body.get("asset"), limit=min(int(body.get("limit", 15)), 40),
                )
            elif path.path == "/api/graph/auto-trace":
                data = auto_trace(
                    body.get("address", ""), chain=body.get("chain", "solana"),
                    direction=body.get("direction", "out"), max_hops=int(body.get("max_hops", 2)),
                    min_amount=float(body.get("min_amount", 1.0) or 0),
                    max_nodes=int(body.get("max_nodes", 18)),
                )
            elif path.path == "/api/native-osint/snapshot":
                data = capture_local_snapshot(body.get("url", ""))
            elif path.path == "/api/cluster":
                data = analyze_cluster(
                    body.get("addresses", []),
                    min_confidence=float(body.get("min_confidence", 0.45) or 0.45),
                )
            elif path.path == "/api/exploit-scorecard":
                data = score_exploit(body.get("signatures", []))
            elif path.path == "/api/monitors":
                data = upsert_monitor(
                    body.get("address", ""), chain=body.get("chain", "solana"),
                    kind=body.get("kind", "wallet"), label=body.get("label", ""),
                    min_delta=float(body.get("min_delta", 0) or 0),
                    webhook_url=body.get("webhook_url", ""), enabled=bool(body.get("enabled", True)),
                )
            elif path.path == "/api/monitors/poll":
                data = poll_monitors(monitor_id=body.get("id"))
            elif path.path == "/api/monitors/daemon":
                action = str(body.get("action") or "status").lower()
                if action == "start":
                    data = MONITOR_DAEMON.start(body.get("interval"))
                elif action == "stop":
                    data = MONITOR_DAEMON.stop()
                else:
                    data = MONITOR_DAEMON.status()
            elif path.path == "/api/graph/export":
                fmt = str(body.get("format", "canvas")).strip().lower()
                if fmt == "mermaid":
                    data = {"format": "mermaid", "mermaid": export_mermaid(body)}
                else:
                    data = {"format": "obsidian_canvas_v1", "canvas": export_obsidian_canvas(body)}
            else:
                return self.json_response({"error": "Unknown endpoint."}, 404)
        except (ValueError, json.JSONDecodeError) as error:
            return self.json_response({"error": str(error)}, 400)
        except (KeyError, IndexError, TypeError):
            return self.json_response({"error": "An evidence provider returned an unexpected response."}, 502)
        except LookupError as error:
            return self.json_response({"error": str(error)}, 404)
        except (RuntimeError, URLError, TimeoutError, SQLiteError) as error:
            return self.json_response({"error": str(error)}, 502)
        self.json_response(data)

    def do_DELETE(self):
        if not self._host_allowed():
            return self.json_response({"error": "Open Casebook through its configured host URL."}, 400)
        path = urlsplit(self.path)
        query = {key: values[0] for key, values in parse_qs(path.query, max_num_fields=4).items()}
        try:
            if path.path.startswith("/api/cases/"):
                owner = resolve_wallet_from_headers(self.headers) or "local"
                data = delete_case(path.path.removeprefix("/api/cases/"), owner_wallet=owner)
            elif path.path.startswith("/api/threads/"):
                owner = resolve_wallet_from_headers(self.headers) or "local"
                data = delete_thread(path.path.removeprefix("/api/threads/"), owner_wallet=owner)
            elif path.path.startswith("/api/bundles/"):
                owner = resolve_wallet_from_headers(self.headers) or "local"
                data = delete_published_bundle(path.path.removeprefix("/api/bundles/"), owner_wallet=owner)
            elif path.path == "/api/labels":
                owner = resolve_wallet_from_headers(self.headers) or "local"
                data = delete_label(query.get("address", ""), owner_wallet=owner)
            elif path.path == "/api/watchlists":
                owner = resolve_wallet_from_headers(self.headers) or "local"
                data = delete_watch(query.get("address", ""), owner_wallet=owner)
            elif path.path == "/api/monitors":
                data = delete_monitor(query.get("id", ""))
            else:
                return self.json_response({"error": "Unknown endpoint."}, 404)
        except ValueError as error:
            return self.json_response({"error": str(error)}, 400)
        except LookupError as error:
            return self.json_response({"error": str(error)}, 404)
        except SQLiteError as error:
            return self.json_response({"error": str(error)}, 502)
        self.json_response(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=os.environ.get("CASEBOOK_BIND_HOST") or "127.0.0.1")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT") or 8787))
    args = parser.parse_args()
    warm_network_pulse_async()
    warm_defillama_catalog_async()
    with ThreadingHTTPServer((args.host, args.port), Handler) as server:
        print(f"Casebook listening on http://{args.host}:{server.server_port}", flush=True)
        server.serve_forever()
