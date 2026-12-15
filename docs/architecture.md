# Casebook technical architecture

## System overview

```mermaid
flowchart LR
  UI["Web terminal (web/)<br/>Anadu & Canvas, Explorer, Workspace, #profile, #case"]
  API["Local Python server (scripts/serve.py)<br/>REST and SSE"]
  ANADU["Anadu runner<br/>anadu_chat.py, anadu_study.py"]
  LLM["OpenAI-compatible model endpoint<br/>Qwen4-35B-A3B + LoRA (llama.cpp CUDA)"]
  ENG["Forensic engines<br/>Solana, EVM/BTC/Tron, Bridges, Graph<br/>Clustering, Scorecard, PnL, SQL, OSINT"]
  LEAN["Lean 4 verifier<br/>proofs/Casebook.lean (v4.36.0)"]
  DB["Local SQLite stores<br/>~/.casebook/{cases,wallets,programs,monitors}.sqlite3"]

  UI <-->|"JSON / SSE"| API
  API --> ANADU
  API --> ENG
  ANADU <-->|"Streamed thoughts and JSON tool calls"| LLM
  ANADU --> ENG
  ANADU --> LEAN
  ENG --> LEAN
  ENG <--> DB
```

Casebook separates data collection, formal math checks, model reasoning, and local persistence:

- Live RPC and explorer observations are hashed with SHA-256 and stored in the active case's evidence locker.
- Balance conservation, exploit net-flow sums, cost-basis totals, and slot order checks run in Lean 4 (`proofs/Casebook.lean`) instead of relying on language-model arithmetic.
- If `ANADU_API_URL` is unset, paused, or unreachable, Anadu falls back to `deep_deterministic_investigate` so live on-chain tracing and graph building still complete.

## Backend modules (`scripts/`)

| Module | Role |
| --- | --- |
| `serve.py` | Multi-threaded HTTP server (`ThreadingHTTPServer`). Serves static files from `web/`, loads local `.env`, pre-warms live network pulse on startup, exposes `/healthz`, binds `CASEBOOK_BIND_HOST` (`127.0.0.1` locally or `0.0.0.0` in Docker/cloud) with strict `Host` validation, enforces public-mode per-IP Anadu rate limiting (`CASEBOOK_ANADU_RPM`), and serves REST and SSE endpoints. |
| `anadu_study.py` | Runs `converse()` (natural chat and autonomous tool calling) and `study()` (structured benchmark loop). Houses the 29-tool registry (`read_tool`, including `coingecko_token`), cross-chain Solana & EVM per-turn Lean 4 verification (`verify_live_claim`, `verify_turn_evidence`), embedded JSON tool extraction (`parse_decision`), and a synthesis pass if a tool call truncates. |
| `anadu_chat.py` | Extracts Solana, EVM, Bitcoin, Tron, `.sol`, `.eth`, URL, and Discord Snowflake seeds, pre-resolves ENS and SNS domains, merges uploaded screenshot OCR leads, streams `/v1/chat/stream` with `/v1/chat/completions` fallback, runs `auto_verify_observations` for deterministic Lean 4 checks over observed receipts, and executes deterministic failover when needed. |
| `incident_intake.py` | Extracts SHA-256-hashed OCR incident leads from PNG/JPEG/WebP screenshots, parses multi-format case files (`.pdf`, `.docx`, `.xlsx`, `.csv`, `.tsv`, `.md`, `.txt`, `.html`, `.canvas`, `.json`) using stdlib decoders, fetches public X/Twitter post text and metadata, and pre-warms/queries DefiLlama and GitHub in parallel for protocol discovery. |
| `trench_scan.py`, `attribution.py` | Scans Pump.fun/PumpSwap/Raydium/SPL mints for slot-0 team-wallet bundling, Jito tips, shared SOL funder rings, Token-2022 traps, and Lean 4 bundled supply proofs; provides cross-chain Solana + EVM CEX/mixer registry lookups (`lookup_entity_fast`) and 1-hop deposit-sweep freeze-target detection (`detect_cex_freeze_targets`). |
| `inscribe_agent.py` | Non-custodial Solana SPL Memo v2 inscription builder and live mainnet RPC verifier (`<= 500` UTF-8 bytes/tx raw-bytes frames for `proofs/Casebook.lean` and Anadu's brain spec with deterministic lossless SHA-256 reassembly) plus Arweave/Irys (paid in SOL) manifests. |
| `report_gen.py` | Synthesizes whole-thread investigations, observations, and Lean 4 proofs into chronological fund-flow tables, automated Exchange Freeze & Subpoena Target tables, verified attribution vs. unverified off-chain lead sections, filtered spoof summaries, ≤280-character numbered social threads (`1/N ...`), Law-Enforcement & Exchange Freeze Dossiers, and Markdown / printable PDF forensic briefs with a SHA-256 receipt appendix. |
| `wallet_auth.py` | Implements Solana Ed25519 challenge-response sign-in, replay-protected single-use nonces, and HMAC-SHA256 signed analyst session tokens (`CASEBOOK_SESSION_SECRET` or `~/.casebook/session.key`). |
| `proof_bundle.py` | Packages canonical `casebook.proof-bundle.v1` artifacts (SHA-256 receipt digests, receipts Merkle root, Lean 4 proofs, graph, report), verifies Ed25519 off-chain attestations and live Lean 4 re-checks, and stores published bundles in `cases.sqlite3`. |
| `evidence.py` | Finalized Solana JSON-RPC client (`CASEBOOK_SOLANA_RPC` with HTTP 401/403 failover to public mainnet RPC), base58 key validation, transfer parsing, and bounded backward SOL funding paths. |
| `solana_trace.py` | Reconstructs outer and inner CPI trees, resolves address lookup tables, decodes Anchor IDLs against historical deployment slots, and calls Lean 4 for native lamport reconciliation. |
| `programs.py`, `solana_accounts.py` | Reads Solana deployment slots, upgrade authorities, executable SHA-256 hashes, upgrade diffs (`~/.casebook/programs.sqlite3`), verified source commits, raw Anchor PDA accounts, Token-2022 extensions, stake accounts, and lookup tables. |
| `multichain.py` | Inspects Ethereum, Arbitrum, Base, Bitcoin (with Mempool.space, Blockstream, and Blockchain.info failover), and Tron. Decodes EVM transactions directly over JSON-RPC (ERC-20 and ERC-721 `Transfer`, `Approval`, `ApprovalForAll`, WETH wraps, 4-byte selectors, `symbol()` and `decimals()`, gas fees, timestamps, USD estimates), queries Etherscan V2, Blockscout, or `eth_getLogs` for address history, and flags Unicode homoglyphs and non-canonical spoof token contracts. |
| `bridge_agg.py`, `cctp.py` | Aggregates bridge tracking across Circle CCTP V2, Relay Depository (`deposit_native` Anchor decoding), Mayan Swift and Wormhole, deBridge DLN, and Socket V3, with EVM destination receipt checks. |
| `graph_engine.py` | Runs directional expansion (`expand_node_graph`), chronological multi-hop BFS (`auto_trace`) across Solana and EVM (including ERC-20 drains while filtering Jito tips, vanity dust, and spoof tokens), live graph assembly from Anadu observations, node markers, Mermaid export, and JSON Canvas v1.0 export. |
| `clustering.py` | Clusters Solana wallets and programs by shared upgrade authority, shared SOL funder, and shared fee payer while excluding known public bridge and router infrastructure. |
| `exploit_scorecard.py` | Aggregates 1 to 15 finalized Solana signatures to separate pool burns, attacker extraction, flash-loan lenders, and validator tips with Lean 4 per-mint checks. |
| `portfolio.py`, `pnl_engine.py` | Values SOL, SPL, and Token-2022 balances via CoinGecko Pro, Demo, Public, GeckoTerminal, or DexScreener fallback, and computes FIFO, LIFO, and average-cost PnL with Lean 4 cent reconciliation. |
| `impersonator.py` | Scans SPL and Token-2022 accounts for active delegates, external close authorities, and frozen states, and runs non-broadcast Solana transaction simulation. |
| `wallet.py`, `wallet_archive.py`, `wallet_feed.py` | Paginates finalized mentions, scans bounded UTC incident windows (`wallet_history_window`), reads Kamino snapshots, maintains a resumable SQLite token-account archive (`~/.casebook/wallets.sqlite3`), and classifies multi-wallet activity. |
| `network_pulse.py` | Fetches live Solana and Ethereum blocks plus SOL, ETH, and BTC prices in parallel with stale-while-revalidate caching. |
| `sql_studio.py` | Executes `SELECT` and `WITH` SQL queries against local SQLite tables with `PRAGMA query_only = ON` and blocked mutating keywords. |
| `monitor.py`, `cases.py` | Stores `owner_wallet`-scoped Anadu threads, saved cases, evidence lockers, private labels, watchlists, workspace summaries, and local-to-wallet claiming (`~/.casebook/cases.sqlite3`), and runs a background multi-chain breakout and program-upgrade watcher (`~/.casebook/monitors.sqlite3`) with optional HTTPS webhooks. |
| `native_osint.py`, `web_archive.py`, `osint_hub.py` | Resolves on-chain `.sol` SNS PDAs, `.eth` ENS names, GitHub profiles, Discord Snowflake timestamps, RDAP, DoH, and ASN telemetry, Wayback CDX history, and local SHA-256 webpage snapshots. |
| `verification.py`, `workflow.py` | Subprocess bridge to Lean 4 (`proofs/Casebook.lean`) and LangGraph market replay candidate ranking. |

## HTTP and SSE API

### Agent and report endpoints

- `POST /api/anadu-stream` returns `text/event-stream` events: `thinking`, `thought` (streamed `<think>` deltas), `answer_delta`, `tool_start`, `tool_done` (with incremental `assembled_case`), `proof`, `tool_error`, and `done`.
- `POST /api/anadu-chat` returns the same final payload as a single JSON response.
- `POST /api/anadu-intake-image` hashes an uploaded PNG/JPEG/WebP incident screenshot with SHA-256, runs OCR, and returns structured incident leads.
- `POST /api/anadu-intake-file` extracts addresses, tx hashes, UTC timestamps, and structured excerpts from `.pdf`, `.docx`, `.xlsx`, `.csv`, `.tsv`, `.md`, `.txt`, `.html`, `.canvas`, and `.json` case files.
- `POST /api/anadu-report` converts an investigation result into numbered sections, a Law-Enforcement & Exchange Freeze Dossier (`law_enforcement_brief` + `cex_freeze_targets`), and a Markdown dossier.
- `GET /api/agent/inscription-manifest`, `POST /api/agent/inscription-tx`, `POST /api/agent/inscription-broadcast`, and `GET /api/agent/inscription-verify` package, non-custodially sign, broadcast, and verify Solana SPL Memo v2 and Arweave/Irys inscriptions directly against Solana mainnet RPC.

### Explorer, analysis, and storage endpoints

- `GET /healthz`, `GET /api/status`, `GET /api/anadu-warmup`, `GET /api/network/pulse` (`?refresh=1` forces a fresh RPC read).
- `GET /api/multichain`, `GET /api/coingecko/token`, `GET /api/trace`, `GET /api/program`, `GET /api/account`, `GET /api/wallet-history` (supports `?around_utc=&window_minutes=`), `GET /api/portfolio`, `GET /api/address-archive`, `GET /api/positions`, `GET /api/funding`, `GET /api/funding-timing`, `GET /api/attribution`, `GET /api/entity`, `GET /api/trench-scan`, `GET /api/launch`, `GET /api/bridge`, `GET /api/bridge-agg`, `GET /api/pnl`, `GET /api/pnl.csv`, `GET /api/impersonator`, `GET /api/feed`.
- `GET /api/incident/protocol`, `GET /api/incident/social`.
- `POST /api/graph/auto-trace`, `POST /api/graph/expand`, `POST /api/graph/export` (`canvas` or `mermaid`).
- `POST /api/cluster`, `POST /api/exploit-scorecard`, `POST /api/simulate`.
- `GET /api/sql/presets`, `POST /api/sql/run`.
- `GET / POST / DELETE` on `/api/cases`, `/api/cases/<id>`, `/api/cases/<id>/pin`, `/api/labels`, `/api/watchlists`, `/api/monitors`, `/api/monitors/alerts`, `/api/monitors/poll`, `/api/monitors/daemon`.
- `GET /api/native-osint/identity`, `GET /api/native-osint/net`, `GET / POST /api/native-osint/snapshot(s)`, `GET /api/web-archive`, `GET / POST /api/osint/*`.

### Auth, threads, and workspace endpoints

- `GET /api/auth/me`, `POST /api/auth/challenge`, `POST /api/auth/verify`.
- `GET / POST /api/profile` (wallet-scoped minimalist Analyst Profile metadata + unified chronological past activity).
- `GET / POST /api/threads`, `GET / DELETE /api/threads/<id>`, `POST /api/threads/claim`.
- `GET /api/workspace`, `POST /api/workspace/claim`.
- `GET /api/bundles`, `GET / DELETE /api/bundles/<id>`, `POST /api/bundles/prepare`, `POST /api/bundles`, `POST /api/bundles/verify`.

## Inference and LoRA serving

Anadu's fine-tuned weights are saved as a rank-16 PEFT LoRA adapter (`adapter_model.safetensors`, SHA-256 `4e0fe3d0...`) targeting GatedDeltaNet linear-attention layers (`in_proj_qkv`, `in_proj_z`, `out_proj`) and sparse attention layers (`q_proj`, `k_proj`, `v_proj`, `o_proj`) of `Qwen4-35B-A3B`.

When serving via CUDA `llama-server` (`llama.cpp`):

1. The `qwen4exp` GGUF checkpoint merges `in_proj_qkv` (`8192 x 2048`) and `in_proj_z` (`4096 x 2048`) into `blk.{bid}.attn_qkv_gate.weight` (`12288 x 2048`).
2. At adapter conversion time, those two rank-16 LoRAs are combined into an exact block-diagonal rank-32 LoRA (`A_fused = [A_qkv; A_z]`, `B_fused = 2.0 * block_diag(B_qkv, B_z)` so `alpha / rank = 16 / 32 * 2.0 = 1.0` matches the original scaling). All other layers map 1-to-1 with shape verification.
3. `llama-server` runs with `--flash-attn on --reasoning-format deepseek --reasoning-budget 280 -c 16384`, separating `reasoning_content` from final `content` or JSON tool calls (~48 tokens/sec and ~1.5s warm TTFT on one NVIDIA L4 24 GB GPU).

## Security and local storage

- `scripts/serve.py` defaults `CASEBOOK_BIND_HOST` to `127.0.0.1` and enforces strict `Host` validation, while Docker/hosted deployments can bind `0.0.0.0` with per-IP Anadu rate limiting (`CASEBOOK_ANADU_RPM`).
- `scripts/sql_studio.py` permits only `SELECT` and `WITH` statements, rejects mutating SQL keywords and `ATTACH`/`PRAGMA`, and opens SQLite with `PRAGMA query_only = ON`.
- Local keys live in `.env` (gitignored). A repository pre-commit check scans staged paths before every commit.
- Local state and SQLite databases live under `~/.casebook/`: `session.key` (or `CASEBOOK_SESSION_SECRET`, used to sign Solana wallet session tokens), `cases.sqlite3` (`owner_wallet`-scoped Anadu threads, `analyst_profiles`, cases, evidence lockers, labels, watchlists, snapshots, OSINT notes), `wallets.sqlite3` (resumable Solana transfer archive), `programs.sqlite3` (program deployment observations and upgrade diffs), and `monitors.sqlite3` (breakout monitors and alert log).
