# Casebook Product Design

Casebook is an autonomous Solana and cross-chain forensic terminal for security researchers, protocol war-rooms, market analysts, and on-chain investigators. Its starting point is any public identifier — a Solana or EVM address, transaction signature/hash, program ID, PDA, `.sol` / `.eth` name, URL, or natural-language investigative question. Every finding stays linked to immutable receipts, SHA-256 hashes, and Lean 4 formal checks so another analyst can independently reproduce the result.

---

## Workspaces & Core Experience

Casebook distills complex blockchain forensics into **3 focused workspaces** plus a **1-click Use Cases launcher** and global `/` command bar:

| Workspace | Purpose | Key Capabilities |
| --- | --- | --- |
| **Investigate** | Autonomous AI investigation & live fund-flow mapping | Chat naturally with **Anadu** (plain English & crypto slang), observe real-time streamed reasoning thoughts and live tool execution, interrupt & steer mid-run, watch the isolated **Live Flow Canvas** assemble chronologically on the right (pan/zoom/drag, auto-layout, double-click expand, PNG/SVG/Mermaid/JSON Canvas export), and generate publication-style numbered forensic reports in 1 click. |
| **Inspect** | Live network explorer & deep single-entity inspection | Opens onto a pre-warmed **Live Network Pulse** (Solana & Ethereum live blocks, TPS, base fees, clickable finalized txs, and SOL/ETH/BTC USD quotes). One smart bar auto-routes Solana wallets/txs/programs/PDAs, EVM `0x` wallets/txs (decoding ERC-20/721 transfers, approvals, selectors, USD estimates, and fake-contract spoofs), Bitcoin, Tron, `.sol` SNS, and `.eth` ENS — alongside Transaction & CPI Tracer, Multi-Tx Exploit Scorecard, Program Audit & Upgrade Diffs, 5-Protocol Bridge Tracker, and Wallet/Program Clustering. |
| **Workspace** | Persistent operations & analytics | Local SQLite **Cases & Private Labels**, background multi-chain **Breakout & Upgrade Monitors** + classified multi-wallet feed, **SQL Query** studio over indexed tables, historical **Market Replays** (Spot / Perps / Prediction with LangGraph ranking & Lean 4 checks), **Archives & Net** (Wayback CDX, local SHA-256 webpage snapshots, `.sol`/`.eth`/GitHub/Discord/RDAP/DoH/ASN intel), and **Benchmarks**. |

---

## Forensic Design Principles

### 1. Evidence-First Attribution
A wallet can act as a fee payer, transaction signer, program upgrade authority, token-account owner, spender, or venue subaccount. Casebook strictly separates **cryptographic proofs** (finalized signatures, upgrade authority matches, Lean 4 conservation checks) from **behavioral leads** (shared funders, same-slot fills, fee-payer overlaps) and **private analyst labels**.

### 2. Anti-Noise & Spoof-Filtering by Default
Real-world drain and exploit traces are heavily polluted by vanity address-poisoning dust, Jito MEV tip accounts, and scam ERC-20 contracts impersonating canonical symbols (`WBTC`, `USDC`, `USDT`, `WETH`) via both Unicode homoglyphs (`ẆBTC`) and non-canonical contract addresses. Casebook flags and isolates these decoys automatically during both single-tx inspection and multi-hop graph tracing.

### 3. Formal Math Over Mental Arithmetic
LLMs and spreadsheets make silent precision errors on 9-decimal lamports, 8-decimal WBTC, and multi-round flash-loan loops. Casebook delegates lamport conservation, multi-tx net extraction sums, cost-basis PnL totals, and funding slot chronology directly to **Lean 4** (`proofs/Casebook.lean`).

### 4. Reproducible Artifacts
Every case saves its graph layout, SHA-256-hashed tool receipts, Lean 4 proof verdicts, and local webpage snapshots into `~/.casebook/cases.sqlite3`, and exports cleanly as high-DPI PNG images, vector SVG diagrams, Mermaid flowcharts, JSON Canvas v1.0 files, CSV PnL ledgers, and numbered Markdown forensic reports.

---

## Market & Incident Investigation Coverage

| Domain | Core Investigative Questions Supported | Primary Evidence Sources |
| --- | --- | --- |
| **Exploits & Drains (Solana & EVM)** | Which contract or authority was abused? Which ERC-20/SPL tokens moved in a `0 ETH` drain tx? Were unlimited approvals or fake-token poisoning traps involved? Where did downstream splits land? | Finalized CPI trees, Anchor IDLs at historical deployment slots, EVM `Transfer`/`Approval`/`ApprovalForAll` logs, multi-tx Lean 4 Exploit Scorecards, multi-hop ERC-20/SOL `auto_trace`. |
| **Cross-Chain Exits** | Which bridge protocol moved stolen funds off Solana onto Ethereum, Arbitrum, or Base, and which destination wallet received the fill? | Circle CCTP V2 attestations, Relay Depository Anchor `deposit_native` logs, Mayan Swift / Wormhole, deBridge DLN, and Socket V3. |
| **Launchpads & Coordination** | Which fresh wallets accumulated in the anchor launch window, and do they share a slot, signer, fee payer, or earlier SOL funder? | Finalized launch-window receipts (`launch_cohorts.py`), backward SOL funding paths, and wallet/program clustering. |
| **Spot, Perps & Prediction Replays** | Did a price move reflect two-sided wash turnover or concentrated buying? How much perp imbalance remains without the largest subaccount? Which sampled owners drove prediction turnover? | Historical GeckoTerminal & CoinGecko OHLCV/price benchmarks, Velocity taker fills, Jupiter Predict position histories, LangGraph candidate ranking, and Lean 4 replay proofs. |
| **Off-Chain Provenance** | When was a Discord ID created? What did a project page or announcement show before deletion? Which ASN/DNS infrastructure hosts a phishing domain? | Direct `.sol` SNS PDAs, `.eth` ENS records, Discord Snowflake timestamps, Wayback CDX history, local SHA-256 webpage snapshots, and RDAP/DoH/ASN telemetry. |

---

## Minimum Provenance Record

| Record Type | Required Fields |
| --- | --- |
| **On-chain receipt** | Chain, slot/block, UTC timestamp, tx signature/hash, instruction path or log index, program/contract, asset & exact atomic amount, participants & roles. |
| **Formal check** | Lean 4 theorem name, exact integer inputs, verdict (`verified` / `reconciled` / `contradicted` / `unresolved`). |
| **Market quote** | Provider tier (`CoinGecko Pro` / `Demo` / `Public` / `GeckoTerminal` / `DexScreener`), retrieval time, source URL, quote currency. |
| **Case artifact** | SHA-256 content hash, source URL or tool request, observation timestamp, review distinction (confirmed receipt vs lead). |
