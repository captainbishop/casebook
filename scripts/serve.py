"""Run the Casebook prototype and its read-only APIs on localhost."""

import argparse
import gzip
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import shutil
from sqlite3 import Error as SQLiteError
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit

from anadu_chat import backend_status as anadu_backend_status, investigate as anadu_investigate
from attribution import attribute_address
from cctp import pair_bridge
from evidence import ROOT, recent_funding
from launch_cohorts import launch_cohorts
from market import address_activity
from portfolio import portfolio
from programs import inspect_program, read_build_registry
from solana_accounts import inspect_account
from solana_trace import trace_transaction
from verification import check_funding_timing, inspect_receipt
from workflow import review
from wallet import kamino_positions, wallet_history
from wallet_archive import wallet_archive


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / "web"), **kwargs)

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
        port = self.server.server_port
        if self.headers.get("Host") not in {f"127.0.0.1:{port}", f"localhost:{port}"}:
            return self.json_response({"error": "Open Casebook through its localhost URL."}, 400)
        path = urlsplit(self.path)
        if not path.path.startswith("/api/"):
            return super().do_GET()
        try:
            query = {key: values[0] for key, values in parse_qs(path.query, max_num_fields=6).items()}
            if path.path == "/api/status":
                lean_bin = shutil.which(os.environ.get("CASEBOOK_LEAN") or "lean")
                data = {
                    "network": "Solana mainnet",
                    "lean_available": lean_bin is not None,
                    "coingecko_pro": bool(os.environ.get("COINGECKO_PRO_API_KEY")),
                    "custom_rpc": bool(os.environ.get("CASEBOOK_SOLANA_RPC")),
                    "anadu": anadu_backend_status(),
                }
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
                data = wallet_history(query.get("address", ""), query.get("before"), query.get("until"))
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
                data = attribute_address(query.get("address", ""))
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
            else:
                return self.json_response({"error": "Unknown endpoint."}, 404)
        except ValueError as error:
            return self.json_response({"error": str(error)}, 400)
        except LookupError as error:
            return self.json_response({"error": str(error)}, 404)
        except (RuntimeError, URLError, TimeoutError, SQLiteError) as error:
            return self.json_response({"error": str(error)}, 502)
        except (KeyError, IndexError, TypeError) as error:
            return self.json_response({"error": "An evidence provider returned an unexpected response."}, 502)
        self.json_response(data)

    def do_POST(self):
        port = self.server.server_port
        if self.headers.get("Host") not in {f"127.0.0.1:{port}", f"localhost:{port}"}:
            return self.json_response({"error": "Open Casebook through its localhost URL."}, 400)
        path = urlsplit(self.path)
        if path.path != "/api/anadu-chat":
            return self.json_response({"error": "Unknown endpoint."}, 404)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 65536:
                raise ValueError("Request body must be between 1 and 65536 bytes.")
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(body, dict):
                raise ValueError("Expected a JSON object with question and optional seed.")
            data = anadu_investigate(body.get("question", ""), body.get("seed"))
        except (ValueError, json.JSONDecodeError) as error:
            return self.json_response({"error": str(error)}, 400)
        except LookupError as error:
            return self.json_response({"error": str(error)}, 404)
        except (RuntimeError, URLError, TimeoutError, SQLiteError) as error:
            return self.json_response({"error": str(error)}, 502)
        except (KeyError, IndexError, TypeError):
            return self.json_response({"error": "An evidence provider returned an unexpected response."}, 502)
        self.json_response(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8787)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        print(f"Casebook listening on http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()
