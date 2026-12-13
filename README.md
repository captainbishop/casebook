# Solana Casebook

[Run locally](#run-locally) · [Workspaces](#workspaces) · [Forensic engines](#forensic-engines) · [Anadu and benchmarks](#anadu-and-benchmarks) · [Lean 4 verification](#lean-4-verification) · [Architecture](docs/architecture.md) · [Product design](docs/product.md) · [Data attribution](#data-attribution)

Solana Casebook is a local Solana and cross-chain investigation terminal. Its agent, Anadu, uses a fine-tuned Qwen4-35B-A3B adapter alongside live RPC readers and Lean 4 formal proofs. You can inspect wallets, decode Solana CPI trees and EVM token drains, trace multi-hop outflows across bridges, run SQL queries over indexed tables, and export numbered forensic reports.

![Casebook Investigate workspace with Anadu and live flow canvas](docs/investigate.png)

## Run locally

Python 3.12 or newer is required. Lean 4 is optional and enables live mathematical proofs. Casebook runs without API keys by falling back to public RPCs and explorers. Adding optional credentials in a local `.env` file increases rate limits and historical reach.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts/serve.py
```

On macOS or Linux, use `.venv/bin/python` instead of `.\.venv\Scripts\python.exe`.

Open [http://127.0.0.1:8787](http://127.0.0.1:8787).

### Optional environment file

Copy `.env.example` to `.env` (gitignored). `scripts/serve.py` loads `.env` automatically at startup without overriding variables already set in your shell.

| Variable | Purpose | Fallback when unset |
| --- | --- | --- |
| `CASEBOOK_SOLANA_RPC` | Dedicated Solana mainnet or archive RPC URL | Public Solana mainnet RPC (also falls back on HTTP 401 or 403) |
| `CASEBOOK_ETHEREUM_RPC`, `CASEBOOK_ARBITRUM_RPC`, `CASEBOOK_BASE_RPC` | Dedicated EVM mainnet RPC URLs | Public EVM RPC pool |
| `ETHERSCAN_API_KEY` | Etherscan V2 multi-chain history and ERC-20 transfer lists | Blockscout v2 and direct RPC `eth_getLogs` |
| `COINGECKO_PRO_API_KEY`, `COINGECKO_DEMO_API_KEY` | CoinGecko Pro or Demo pricing and wallet PnL | Public CoinGecko, GeckoTerminal, and DexScreener |
| `ANADU_API_URL`, `ANADU_MODEL`, `ANADU_API_KEY` | OpenAI-compatible remote Anadu inference server | Local deterministic evidence and Lean 4 engine |
| `CASEBOOK_LEAN` | Explicit path to the `lean` executable | Discovers `lean` on `PATH` |

## Workspaces

The interface has three workspaces, a global `/` command bar, and a Use Cases drawer that jumps straight to each workflow.

Investigate pairs Anadu on the left with a live flow canvas on the right. Anadu streams its reasoning, runs live on-chain and web tools, checks math in Lean 4, and lets you stop and steer mid-run. Each new case opens on a blank canvas with 60 fps pan, zoom, drag, auto-layout, double-click node expansion, and PNG, SVG, Mermaid, and JSON Canvas exports. Once a run finishes, you can generate a numbered forensic thread and Markdown dossier from the response card.

Inspect opens on a pre-warmed live network pulse showing recent Solana mainnet slots, TPS, epoch progress, finalized transactions, Ethereum mainnet blocks, base fees, and live SOL, ETH, and BTC prices. A single lookup bar routes Solana addresses, signatures, programs, PDAs, EVM `0x` addresses and transactions, Bitcoin, Tron, `.sol` SNS names, and `.eth` ENS names to the right view.

Workspace holds saved SQLite cases and private labels, background multi-chain breakout and program-upgrade monitors, a classified multi-wallet feed, the SQL query studio, historical market replays (Spot, Perps, and Prediction), native identity and network tools with a local SHA-256 webpage snapshotter, and agent benchmarks.

![Casebook Inspect live Solana and Ethereum network pulse](docs/terminal.png)

## Forensic engines

| Capability | Scripts and routes | Behavior |
| --- | --- | --- |
| Autonomous agent and reports | `anadu_chat.py`, `anadu_study.py`, `report_gen.py` (`/api/anadu-stream`, `/api/anadu-report`) | Streams live thoughts and tool calls over SSE, resolves `.sol` and `.eth` domains automatically, builds SHA-256 evidence lockers and flow graphs, and writes numbered reports. |
| Solana transaction and CPI tracer | `solana_trace.py` (`/api/trace`) | Reconstructs outer and nested inner calls, resolves address lookup tables, decodes Anchor IDLs at historical deployment slots, flags pre-upgrade mismatches, and checks lamport conservation in Lean 4. |
| Multi-tx exploit scorecard | `exploit_scorecard.py` (`/api/exploit-scorecard`) | Aggregates 1 to 15 finalized Solana signatures to separate pool burns, attacker net extraction, flash-loan lenders, and validator tips with per-mint Lean 4 proofs. |
| Program audit and PDA decoder | `programs.py`, `solana_accounts.py` (`/api/program`, `/api/account`) | Records deployment slots, upgrade authorities, executable SHA-256 hashes, upgrade diffs, verified-build commits, raw Anchor PDA structs, Token-2022 extensions, lookup tables, and stake accounts. |
| Multi-chain EVM, Bitcoin, and Tron | `multichain.py` (`/api/multichain`) | Decodes EVM receipts directly over JSON-RPC (ERC-20 and ERC-721 transfers, unlimited approvals, `ApprovalForAll`, WETH wraps, 4-byte selectors, token metadata, gas fees, and USD estimates), inspects Bitcoin UTXOs and Tron accounts, and filters Unicode homoglyphs and fake-contract spoof tokens. |
| Cross-chain bridge tracker | `bridge_agg.py`, `cctp.py` (`/api/bridge-agg`, `/api/bridge`) | Resolves Solana to EVM bridge transfers across Circle CCTP V2, Relay Depository (`deposit_native` IDL decoding), Mayan Swift and Wormhole, deBridge DLN, and Socket V3. |
| Auto-trace and flow graph | `graph_engine.py` (`/api/graph/auto-trace`, `/api/graph/expand`, `/api/graph/export`) | Traces multi-hop chronological flows across Solana and EVM (including ERC-20 token drains), filters Jito tips, vanity dust, and spoofed token contracts, and exports PNG, SVG, Mermaid, and JSON Canvas v1.0. |
| Entity and program clustering | `clustering.py` (`/api/cluster`) | Groups Solana wallets and programs by shared upgrade authority, shared SOL funder, and shared fee payer while separating known bridges and routers. |
| Cost-basis PnL and delegate audit | `pnl_engine.py`, `impersonator.py`, `portfolio.py` (`/api/pnl`, `/api/impersonator`, `/api/portfolio`) | Computes FIFO, LIFO, and average-cost PnL with missing-basis warnings and Lean 4 cent reconciliation, scans SPL and Token-2022 active delegates and close authorities, and values wallet holdings. |
| SQL analytics and monitors | `sql_studio.py`, `monitor.py`, `wallet_feed.py` (`/api/sql/run`, `/api/monitors/*`, `/api/wallet-feed`) | Runs `SELECT`-only SQL over indexed local tables (`wallet_transfers`, `wallet_events`, `market_fills`, `programs`, `cases`), watches Solana and EVM addresses or programs in the background with optional HTTPS webhooks, and classifies multi-wallet activity. |
| Identity, network, and web archives | `native_osint.py`, `web_archive.py` (`/api/native-osint/*`, `/api/web-archive`) | Resolves on-chain `.sol` SNS PDAs, `.eth` ENS names, GitHub profiles, Discord Snowflake timestamps, RDAP, DoH, and ASN records, Wayback CDX history, and local SHA-256 webpage snapshots. |
| Live network pulse | `network_pulse.py` (`/api/network/pulse`) | Pre-warms live Solana and Ethereum block headers, recent transactions, and SOL, ETH, and BTC prices in the background so Inspect renders in under 100 ms. |

## Lean 4 verification

Casebook checks arithmetic and ordering claims against `proofs/Casebook.lean` with Lean 4.36.0.

- Lamport conservation verifies that closing lamports plus network fee equal opening lamports across finalized receipt accounts (`Casebook.nativeBalancesReconcileIff`).
- Signed flow totals verify multi-term sums and exploit net extraction in exact atomic units (`Casebook.signedSumVerifiedIff`).
- Slot chronology detects when a proposed funding transaction occurs in a later finalized slot than its target (`Casebook.fundingChronology`).
- Market replays check spot net flow, perp flow after removing the largest taker, and deduplicated prediction owner counts.

Install Lean 4 from [lean-lang.org/install](https://lean-lang.org/install/) or point `CASEBOOK_LEAN` to your local binary. When Lean is unavailable, Casebook reports that status and still renders all receipts.

## Anadu and benchmarks

Anadu uses a rank-16 LoRA adapter (14,254,080 parameters, verified tensor SHA-256 `4e0fe3d0f993ae8e31b5f1d1312014a3919a2d2e00c7520c4745348f3aa555f9`) trained on the pinned Qwen4-35B-A3B (`UD-IQ2_XXS`) checkpoint across eight rounds on single NVIDIA T4 (16 GB) and NVIDIA L40S (48 GB) GPUs. For interactive streaming, the verified adapter converts via exact block-diagonal fusion into native `llama.cpp` CUDA format (16,384-token context, ~48 tokens/sec on one NVIDIA L4 24 GB GPU).

| Benchmark | Cases | Base Qwen4 | Anadu adapter |
| --- | ---: | ---: | ---: |
| Held-out evidence cards | 77 | 23/77 | 53/77 |
| Blind live mainnet study (`scripts/live_study_benchmark.py`) | 14 | 3/6 (new 6) | 14/14 |
| Public protocol regressions | 5 | - | 4/5 |

Training dialogues use fingerprinted keys that are disjoint from every live mainnet benchmark case. See [model/qwen4/README.md](model/qwen4/README.md) and [model/protocol-benchmark/README.md](model/protocol-benchmark/README.md) for training commands and per-case results.

## Testing

Run the full test suite from the project root:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s test
```

All 80 unit tests pass with Lean 4 enabled, covering Solana tracing, Lean 4 proofs, EVM/Bitcoin/Tron decoding, bridge aggregation, clustering, exploit scorecards, cost-basis PnL, SQL queries, monitors, native OSINT, ENS/SNS resolution, streaming conversation, and report generation.

## Data attribution

- Solana mainnet receipts, inventories, Anchor IDLs, and verified builds: [Solana Explorer](https://explorer.solana.com/), [Anchor](https://github.com/solana-foundation/anchor/blob/v0.30.1/lang/src/idl.rs), [solana-verify](https://github.com/otter-sec/solana-verify).
- Market pricing and on-chain token quotes: [CoinGecko API](https://www.coingecko.com/en/api), [GeckoTerminal](https://www.geckoterminal.com), and DexScreener fallback.
- Cross-chain and venue feeds: EVM JSON-RPC, [Etherscan V2](https://docs.etherscan.io/), [Blockscout](https://docs.blockscout.com/), [Circle CCTP V2](https://developers.circle.com/api-reference/cctp/all/get-messages-v2), [Mempool.space](https://mempool.space/docs/api), [Velocity](https://docs.velocity.exchange/developers/data-api), and [Jupiter](https://developers.jup.ag/docs/prediction/position-data).
