# Casebook Technical Architecture

This document describes the system architecture, backend modules, HTTP/SSE API surface, formal verification pipeline, inference serving contract, and local storage schema for **Solana Casebook**.

---

## 1. System Overview

```mermaid
flowchart LR
  UI["Web Terminal (web/)<br/>Investigate · Inspect · Workspace"]
  API["Local Python Server (scripts/serve.py)<br/>REST + Server-Sent Events (SSE)"]
  ANADU["Anadu Orchestrator<br/>anadu_chat.py · anadu_study.py"]
  LLM["OpenAI-Compatible LLM Backend<br/>Qwen4-35B-A3B + Round 8 LoRA (llama.cpp CUDA)"]
  ENG["Native Forensic Engines<br/>Solana · EVM/BTC/Tron · Bridges · Graph<br/>Clustering · Scorecard · PnL · SQL · OSINT"]
  LEAN["Lean 4 Formal Verifier<br/>proofs/Casebook.lean (v4.36.0)"]
  DB["Local SQLite Provenance<br/>~/.casebook/{cases,wallets,programs,monitors}.sqlite3"]

  UI <-->|"JSON / SSE Stream"| API
  API --> ANADU
  API --> ENG
  ANADU <-->|"Streaming thoughts + JSON tool calls"| LLM
  ANADU --> ENG
  ANADU --> LEAN
  ENG --> LEAN
  ENG <--> DB
```

Casebook separates **evidence acquisition**, **mathematical verification**, **AI reasoning**, and **local storage**:
- Every on-chain claim is backed by live RPC / explorer receipts and hashed (`SHA-256`) into the active case's Evidence Locker.
- Numerical conservation, multi-tx exploit sums, cost-basis totals, and slot chronology checks are delegated to **Lean 4** (`proofs/Casebook.lean`) rather than floating-point LLM arithmetic.
- If a remote LLM inference endpoint is unconfigured, paused, or unreachable, Anadu fails over cleanly to Casebook's deterministic multi-hop forensic engine (`deep_deterministic_investigate`) so investigations never stall.

---

## 2. Backend Module Map (`scripts/`)

| Module | Responsibility |
| --- | --- |
| `serve.py` | Multi-threaded localhost HTTP server (`ThreadingHTTPServer`), static asset host (`web/`), auto-loads gitignored `.env`, pre-warms Live Network Pulse on boot, enforces localhost `Host` header guard, serves REST & SSE routes. |
| `anadu_study.py` | Unified `converse()` (natural language + autonomous tool-calling) and `study()` (structured benchmark) loops, 20-tool registry (`read_tool`), Lean 4 `verify_live_claim`, embedded JSON tool extraction (`parse_decision`), and truncated-tool-JSON synthesis guard. |
| `anadu_chat.py` | Seed extraction (Solana base58, EVM `0x`, Bitcoin, Tron, `.sol` SNS, `.eth` ENS, URLs, Discord Snowflakes), pre-resolution of `.eth`/`.sol` naming services, SSE streaming remote generator (`/v1/chat/stream` with `/v1/chat/completions` fallback), and multi-phase deterministic failover. |
| `report_gen.py` | Publication-grade numbered forensic thread (`1/ … 2/ …`) and Markdown dossier generator with SHA-256 receipt appendix and Lean 4 proof badges. |
| `evidence.py` | Finalized Solana JSON-RPC client (`CASEBOOK_SOLANA_RPC` with automatic `401/403` failover to public mainnet RPC), base58 key validation, instruction/transfer parsing, and bounded backward SOL funding tracer. |
| `solana_trace.py` | Full Solana outer + nested CPI execution tree reconstruction, Address Lookup Table (ALT) resolution, deployment-slot-aware Anchor IDL decoding, and Lean 4 native lamport reconciliation. |
| `programs.py` & `solana_accounts.py` | Solana executable deployment inspection, upgrade authority & executable SHA-256 tracking (`~/.casebook/programs.sqlite3`), upgrade diffs, verified-build source matching, and raw Anchor PDA / Token-2022 / stake / ALT account decoding. |
| `multichain.py` | Multi-chain inspector for Ethereum, Arbitrum, Base, Bitcoin, and Tron. Performs RPC-first EVM tx decoding (ERC-20/721 `Transfer`, `Approval` / unlimited approval, `ApprovalForAll`, WETH wraps, 4-byte calldata selectors, on-chain `symbol()`/`decimals()`, gas fees, UTC block time, USD estimates), Etherscan V2 / Blockscout / `eth_getLogs` history, and canonical-contract + Unicode homoglyph spoof-token filtering. |
| `bridge_agg.py` & `cctp.py` | 5-protocol cross-chain bridge aggregator (Circle CCTP V2, Relay Depository Anchor `deposit_native`, Mayan Swift / Wormhole, deBridge DLN, Socket V3) plus EVM destination receipt verification. |
| `graph_engine.py` | Directional node expansion (`expand_node_graph`), chronological multi-hop BFS `auto_trace` across Solana and EVM (including ERC-20 token drains with noise/spoof/Jito-tip filtering), `assemble_graph_from_observations`, node flow markers, Mermaid flowchart export, and JSON Canvas v1.0 export. |
| `clustering.py` | Weighted graph clustering across Solana wallets & programs (upgrade authority = cryptographic proof; shared SOL funder & fee payer = behavioral leads; known bridge/router exclusion). |
| `exploit_scorecard.py` | Multi-transaction (1–15 signatures) Solana exploit net-flow aggregator separating pool burns, attacker extraction, flash-loan lenders, and MEV tips with Lean 4 sum verification per mint. |
| `portfolio.py` & `pnl_engine.py` | Finalized SOL/SPL/Token-2022 valuation with cascading CoinGecko Pro → Demo → Public → GeckoTerminal → DexScreener pricing, plus FIFO/LIFO/Average-Cost realized & unrealized PnL with Lean 4 cent check. |
| `impersonator.py` | Read-only SPL/Token-2022 delegate, external close-authority, and frozen-account auditor plus non-broadcast Solana transaction simulation. |
| `wallet.py`, `wallet_archive.py`, `wallet_feed.py` | Paginated finalized mentions, Kamino position snapshots, resumable SQLite token-account-aware indexer (`~/.casebook/wallets.sqlite3`), and classified multi-wallet feed (swap/bridge/defi/transfer/deploy/memo). |
| `network_pulse.py` | Concurrent stale-while-revalidate live telemetry for Solana mainnet (slot, epoch, TPS, finalized block txs), Ethereum mainnet (block, base fee, gas %, txs), and live SOL/ETH/BTC prices. |
| `sql_studio.py` | Read-only SQLite query engine (`SELECT` / `WITH` only, keyword & pragma blocked, `PRAGMA query_only = ON`) across indexed transfers, events, market fills, programs, and saved cases. |
| `monitor.py` & `cases.py` | Persistent SQLite cases, SHA-256 evidence lockers, private labels, watchlists (`~/.casebook/cases.sqlite3`), and background multi-chain breakout/upgrade monitor daemon (`~/.casebook/monitors.sqlite3`) with optional HTTPS webhooks. |
| `native_osint.py`, `web_archive.py`, `osint_hub.py` | Keyless on-chain `.sol` SNS PDA resolver, `.eth` ENS resolver, GitHub profile lookup, Discord Snowflake decoder, RDAP/DoH/ASN network telemetry, Wayback CDX history, and local SHA-256 webpage snapshotter. |
| `verification.py` & `workflow.py` | Lean 4 subprocess bridge (`proofs/Casebook.lean`) and LangGraph market replay ranking & verification workflow. |

---

## 3. HTTP & SSE API Surface (`scripts/serve.py`)

### Streaming & Agent Endpoints
- `POST /api/anadu-stream` — Primary SSE endpoint (`text/event-stream`). Streams `thinking`, `thought` (real-time `<think>` deltas), `answer_delta`, `tool_start`, `tool_done` (carrying live incremental `assembled_case`), `proof` (Lean 4 verdicts), `tool_error`, and `done` events.
- `POST /api/anadu-chat` — Non-streaming JSON equivalent of `/api/anadu-stream`.
- `POST /api/anadu-report` — Converts any Anadu investigation + observations + Lean 4 proofs into a numbered forensic thread (`1/ … 2/ …`) and Markdown dossier.

### Explorer, Tracing & Analytics Endpoints
- `GET /api/status` — Engine status (`lean_available`, `coingecko_mode`, `custom_rpc`, `anadu`).
- `GET /api/network/pulse` — Pre-warmed live Solana & Ethereum blocks + SOL/ETH/BTC USD prices (`?refresh=1` forces live fetch).
- `GET /api/multichain?q=...&chain=...` — Auto-detecting EVM/Bitcoin/Tron/Solana address & transaction forensics.
- `GET /api/trace?signature=...&program=...` — Full Solana CPI execution tree + Lean 4 lamport proof.
- `GET /api/program?program=...` & `GET /api/account?address=...` — Program audit, upgrade diffs, IDL, and Anchor PDA / Token-2022 state decoding.
- `GET /api/wallet-history`, `/api/portfolio`, `/api/address-archive`, `/api/positions`, `/api/funding`, `/api/funding-timing`, `/api/attribution`, `/api/launch`, `/api/bridge`, `/api/bridge-agg`, `/api/pnl`, `/api/pnl.csv`, `/api/impersonator`, `/api/wallet-feed`.
- `POST /api/graph/auto-trace`, `/api/graph/expand`, `/api/graph/export` (`canvas` or `mermaid`).
- `POST /api/cluster`, `/api/exploit-scorecard`, `/api/simulate`.
- `GET/POST /api/sql/presets`, `/api/sql/run`.
- `GET/POST/DELETE /api/cases`, `/api/cases/<id>`, `/api/cases/<id>/pin`, `/api/labels`, `/api/watchlists`, `/api/monitors`, `/api/monitors/alerts`, `/api/monitors/poll`, `/api/monitors/daemon`.
- `GET/POST /api/native-osint/identity`, `/api/native-osint/net`, `/api/native-osint/snapshot`, `/api/native-osint/snapshots`, `/api/web-archive`, `/api/osint/*`.

---

## 4. Inference & LoRA Serving Architecture

Anadu's fine-tuned weights are stored as a verified rank-16 PEFT LoRA adapter (`adapter_model.safetensors`, SHA-256 `4e0fe3d0…`) targeting both GatedDeltaNet linear-attention layers (`in_proj_qkv`, `in_proj_z`, `out_proj`) and sparse attention layers (`q_proj`, `k_proj`, `v_proj`, `o_proj`) of `Qwen4-35B-A3B`.

For production-speed inference via `llama.cpp` (`llama-server` on CUDA):
1. In the `qwen4exp` GGUF layout, `in_proj_qkv` (`8192 × 2048`) and `in_proj_z` (`4096 × 2048`) are stored as a single merged weight `blk.{bid}.attn_qkv_gate.weight` (`12288 × 2048`).
2. The serving loader converts the verified safetensors adapter once via an **exact block-diagonal rank-32 LoRA fusion** (`A_fused = [A_qkv; A_z]`, `B_fused = 2.0 * block_diag(B_qkv, B_z)` to preserve effective `alpha / rank = 1.0` scaling identically) and maps all remaining layers 1-to-1 with strict tensor-shape verification.
3. `llama-server` runs with `--flash-attn on --reasoning-format deepseek --reasoning-budget 280 -c 16384`, separating streamed `reasoning_content` (`thought` SSE events) from final `content` / tool JSON (`~48 tok/s`, `1.5s` warm TTFT on a single NVIDIA L4 24 GB GPU).

---

## 5. Security & Local Storage Model

- **Localhost binding & Host verification:** `scripts/serve.py` binds strictly to `127.0.0.1` and rejects requests whose `Host` header is not `127.0.0.1:<port>` or `localhost:<port>`.
- **SQL query isolation:** `scripts/sql_studio.py` validates AST/statement prefixes (`SELECT` / `WITH` only), blocks mutating keywords and `ATTACH`/`PRAGMA`, and enforces SQLite `PRAGMA query_only = ON`.
- **Credential hygiene:** Local secrets live strictly in `.env` (gitignored). A repository pre-commit audit checks staged files against accidental credential patterns before every commit.
- **Persistent databases (`~/.casebook/`):**
  - `cases.sqlite3` — saved investigation graphs, evidence lockers, private labels, watchlists, webpage snapshots, OSINT notes.
  - `wallets.sqlite3` — resumable Solana signature & token-account transfer archive.
  - `programs.sqlite3` — observed Solana program deployment slots, hashes, and upgrade history.
  - `monitors.sqlite3` — active Solana/EVM monitors and deduplicated alert log.
