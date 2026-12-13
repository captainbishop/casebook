# Solana Casebook

[Quick Start](#quick-start) · [Workspaces](#workspaces) · [Forensic Engines](#forensic-engines) · [Anadu & Benchmarks](#anadu-agent-and-benchmarks) · [Lean 4 Proofs](#formal-verification-with-lean-4) · [Technical Architecture](docs/architecture.md) · [Product Design](docs/product.md) · [CoinGecko & Solana](#data-sources-and-attribution)

**Solana Casebook** is an autonomous Solana and cross-chain forensic investigation terminal powered by **Anadu** (a fine-tuned Qwen4-35B-A3B investigative agent) and **Lean 4** formal verification. It combines live mainnet execution decoding, multi-hop ERC-20/SOL fund-flow graphing, cross-chain bridge tracking, exploit accounting proofs, local SQL analytics, and publication-grade numbered forensic reports in a single self-contained local terminal.

![Casebook wallet investigation](docs/investigate.png)

---

## Quick Start

Requires **Python 3.12+** (and optionally **Lean 4** for live formal proofs). Works out of the box with zero API keys using public RPCs and automatic fallbacks; add optional RPC/API keys in a gitignored `.env` file for faster archival throughput.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts/serve.py
```

On macOS or Linux, replace `.\.venv\Scripts\python.exe` with `.venv/bin/python`.

Open **[http://127.0.0.1:8787](http://127.0.0.1:8787)**.

### Optional Local Configuration (`.env`)

Copy `.env.example` to `.env` (already in `.gitignore`) and fill in any credentials you want `scripts/serve.py` to auto-load on startup:

| Variable | Purpose | Fallback when unset |
| --- | --- | --- |
| `CASEBOOK_SOLANA_RPC` | Dedicated Solana mainnet / archive RPC URL | Public Solana mainnet RPC (also auto-falls back on HTTP 401/403) |
| `CASEBOOK_ETHEREUM_RPC` / `_ARBITRUM_RPC` / `_BASE_RPC` | Dedicated EVM mainnet RPC URLs | Public EVM RPC pool |
| `ETHERSCAN_API_KEY` | Etherscan V2 multi-chain history & ERC-20 `tokentx` | Blockscout v2 + direct RPC `eth_getLogs` |
| `COINGECKO_PRO_API_KEY` / `COINGECKO_DEMO_API_KEY` | CoinGecko Pro / Demo spot pricing & wallet PnL | Public CoinGecko + GeckoTerminal + DexScreener |
| `ANADU_API_URL` / `ANADU_MODEL` / `ANADU_API_KEY` | OpenAI-compatible remote Anadu inference endpoint | Built-in live autonomous evidence & Lean 4 engine |
| `CASEBOOK_LEAN` | Explicit path to `lean` executable | Discovers `lean` on `PATH` |

---

## Workspaces

Casebook organizes its entire forensic stack into **3 focused workspaces** plus a **1-click Use Cases launcher** and universal `/` command bar:

1. **Investigate** — Split-canvas workspace pairing **Anadu** (streaming live reasoning thoughts, tool calls, Lean 4 proofs, Stop & Steer controls, and 1-click numbered forensic report generation) with an isolated, navigable **Live Flow Canvas** (60 fps pan/zoom/drag, auto-layout, double-click node expansion, PNG/SVG/Mermaid/JSON Canvas export).
2. **Inspect** — Opens directly onto a pre-warmed **Live Network Pulse** (Solana mainnet slot/TPS/epoch/finalized transactions, Ethereum mainnet latest block/base fee/transactions, and live SOL/ETH/BTC USD quotes) paired with a single smart lookup bar that auto-detects Solana addresses/signatures/programs/PDAs, EVM `0x` addresses/txs, Bitcoin, Tron, `.sol` (SNS), and `.eth` (ENS).
3. **Workspace** — Saved SQLite cases & private entity labels, background multi-chain breakout & program-upgrade monitors, classified multi-wallet activity feed, SQL analytics studio, historical market replays (Spot / Perps / Prediction), native identity/network telemetry & SHA-256 webpage snapshotter, and agent evaluation benchmarks.

![Casebook spot market replay](docs/terminal.png)

---

## Forensic Engines

| Capability | Module / Endpoint | What it does |
| --- | --- | --- |
| **Autonomous Investigator & Reports** | `scripts/anadu_chat.py`, `scripts/anadu_study.py`, `scripts/report_gen.py` · `/api/anadu-stream`, `/api/anadu-report` | Streams real-time reasoning, chains live tools across Solana & EVM, resolves `.sol` / `.eth` names automatically, assembles SHA-256 evidence lockers + flow graphs, and generates numbered forensic threads & Markdown dossiers. |
| **Transaction & CPI Tracer** | `scripts/solana_trace.py` · `/api/trace` | Reconstructs nested Solana CPI execution trees, address lookup tables, Anchor IDL roles at historical deployment slots (flagging pre-upgrade mismatches), and Lean 4 lamport balance conservation. |
| **Multi-Tx Exploit Scorecard** | `scripts/exploit_scorecard.py` · `/api/exploit-scorecard` | Aggregates 1–15 finalized Solana signatures to separate pool burns, attacker net extraction, flash-loan lenders, and validator/MEV tips with per-mint Lean 4 proofs. |
| **Program Audit & PDA Decoder** | `scripts/programs.py`, `scripts/solana_accounts.py` · `/api/program`, `/api/account` | Tracks deployment slots, upgrade authorities, executable SHA-256 hashes, upgrade diffs, verified source commits, raw Anchor PDA structs, Token-2022 extensions, lookup tables, and stake accounts. |
| **Multi-Chain EVM / BTC / Tron Forensics** | `scripts/multichain.py` · `/api/multichain` | RPC-first EVM tx decoding (ERC-20/ERC-721 transfers, `Approval` / unlimited approval flags, `ApprovalForAll`, WETH wraps, 4-byte selectors, gas fees, live USD estimates), Bitcoin UTXO inspection, Tron TRX/TRC-20 lookup, plus automatic Unicode homoglyph & fake-contract token-spoofing filters. |
| **5-Protocol Cross-Chain Bridge Tracker** | `scripts/bridge_agg.py`, `scripts/cctp.py` · `/api/bridge-agg`, `/api/bridge` | Resolves Solana ↔ EVM bridge legs across Circle CCTP V2, Relay Depository (`deposit_native` IDL decoding), Mayan Swift / Wormhole, deBridge DLN, and Socket V3. |
| **Multi-Hop Auto-Trace & Flow Graph** | `scripts/graph_engine.py` · `/api/graph/auto-trace`, `/api/graph/expand`, `/api/graph/export` | Chronological multi-hop BFS tracer across Solana and EVM (tracing both native coins and ERC-20 drains while filtering Jito tips, vanity dust, and spoofed token contracts), with PNG, SVG, Mermaid, and JSON Canvas v1.0 exports. |
| **Entity & Program Clustering** | `scripts/clustering.py` · `/api/cluster` | Clusters Solana wallets and programs by shared upgrade authority (cryptographic proof), shared SOL funder, and shared fee payer while isolating public bridge/router infrastructure. |
| **Cost-Basis PnL & Delegate Audit** | `scripts/pnl_engine.py`, `scripts/impersonator.py`, `scripts/portfolio.py` · `/api/pnl`, `/api/impersonator`, `/api/portfolio` | FIFO/LIFO/Average-Cost realized & unrealized PnL with missing-basis warnings and Lean 4 cent reconciliation, SPL/Token-2022 active delegate & close-authority scans, and multi-asset USD valuation. |
| **SQL Analytics & Breakout Monitors** | `scripts/sql_studio.py`, `scripts/monitor.py`, `scripts/wallet_feed.py` · `/api/sql/run`, `/api/monitors/*`, `/api/wallet-feed` | Safe `SELECT`-only SQL over local indexed `wallet_transfers`, `wallet_events`, `market_fills`, `programs`, and `cases`; background Solana/EVM wallet & program-upgrade watcher with optional HTTPS webhooks; classified multi-wallet feed. |
| **Native Identity, Net Intel & Snapshots** | `scripts/native_osint.py`, `scripts/web_archive.py` · `/api/native-osint/*`, `/api/web-archive` | Direct on-chain `.sol` SNS PDA resolution, `.eth` ENS resolution, GitHub profile lookup, Discord Snowflake timestamp decoding, RDAP/DoH/ASN network telemetry, historical Wayback captures, and local SHA-256 webpage snapshotting. |
| **Live Network Pulse** | `scripts/network_pulse.py` · `/api/network/pulse` | Background-prewarmed live Solana mainnet (slot, TPS, epoch, finalized txs) and Ethereum mainnet (block, base fee, gas %, txs) pulse with live SOL/ETH/BTC USD prices. |

---

## Formal Verification with Lean 4

Casebook checks numerical and chronological claims directly against `proofs/Casebook.lean` using **Lean 4.36.0**:

- **Lamport conservation:** Verifies closing lamports plus network fee equal opening lamports across finalized receipt accounts (`Casebook.nativeBalancesReconcileIff`).
- **Signed flow & exploit totals:** Verifies multi-term signed sums and multi-transaction net extraction totals to exact atomic units / cents (`Casebook.signedSumVerifiedIff`).
- **Slot chronology:** Detects contradictions when a proposed funding source appears in a later finalized slot than its target (`Casebook.fundingChronology`).
- **Market replay checks:** Verifies spot net flow, perp taker-excluded flow, and deduplicated prediction owner counts.

Install Lean 4 ([lean-lang.org/install](https://lean-lang.org/install/)) or set `CASEBOOK_LEAN=/path/to/lean`. If Lean is absent, Casebook cleanly reports that status while keeping all underlying receipts visible.

---

## Anadu Agent and Benchmarks

Anadu uses a rank-16 LoRA adapter (`14,254,080` trainable parameters, verified tensor SHA-256 `4e0fe3d0f993ae8e31b5f1d1312014a3919a2d2e00c7520c4745348f3aa555f9`) fine-tuned on the pinned **Qwen4-35B-A3B (`UD-IQ2_XXS`)** checkpoint across 8 progressive curriculum rounds on single **NVIDIA T4 (16 GB)** and **NVIDIA L40S (48 GB)** GPUs. For low-latency interactive serving, the verified adapter is converted via exact block-diagonal fusion into native `llama.cpp` CUDA format (`16,384`-token context, streaming `<think>` reasoning at ~48 tok/s on an **NVIDIA L4 24 GB** GPU).

| Evaluation Suite | Scope | Base Qwen4 | Anadu Adapter |
| --- | --- | ---: | ---: |
| Held-out Evidence Cards | 77 investigation, market & replay cards | 23 / 77 | **53 / 77** |
| Blind Live Mainnet Study (`scripts/live_study_benchmark.py`) | 14 live mainnet cases (Solana CPI/IDL/PDA, blind cross-chain exploit legs, `.sol` PDA, Discord, Wayback) | 3 / 6 *(new 6)* | **14 / 14 (100%)** |
| Public Protocol Regressions | 5 proof-backed protocol investigations | — | **4 / 5** |

All training dialogues are fingerprinted and strictly disjoint from every blind mainnet evaluation case. See [model/qwen4/README.md](model/qwen4/README.md) and [model/protocol-benchmark/README.md](model/protocol-benchmark/README.md) for reproduction commands and full score tables.

---

## Testing & Verification

Run the full automated unit and Lean 4 test suite from the repository root:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s test
```

- **80 / 80 tests passing** (covering Solana tracing, Lean 4 formal proofs, multi-chain EVM/BTC/Tron decoding, bridge aggregation, clustering, exploit scorecards, cost-basis PnL, SQL studio, monitors, native OSINT, ENS/SNS resolution, streaming conversation, and numbered report generation).

---

## Data Sources and Attribution

- **Solana Mainnet:** Finalized RPC receipts, SPL & Token-2022 inventories, Anchor IDLs, and verified build registries ([Solana Explorer](https://explorer.solana.com/), [Anchor IDL](https://github.com/solana-foundation/anchor/blob/v0.30.1/lang/src/idl.rs), [solana-verify](https://github.com/otter-sec/solana-verify)).
- **Market Data:** USD spot pricing, historical SOL benchmarks, and on-chain token quotes powered by [CoinGecko API](https://www.coingecko.com/en/api) (Pro, Demo, and public endpoints) and [GeckoTerminal](https://www.geckoterminal.com), with DexScreener fallback.
- **Cross-Chain & Venue Feeds:** EVM JSON-RPC, [Etherscan V2](https://docs.etherscan.io/), [Blockscout](https://docs.blockscout.com/), [Circle CCTP V2](https://developers.circle.com/api-reference/cctp/all/get-messages-v2), [Mempool.space](https://mempool.space/docs/api), [Velocity](https://docs.velocity.exchange/developers/data-api), and [Jupiter](https://developers.jup.ag/docs/prediction/position-data).
