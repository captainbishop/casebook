<p align="center">
  <img src="docs/banner.svg" alt="Casebook, autonomous Solana and cross-chain forensic investigation terminal with Lean 4 proofs" width="100%">
</p>

<p align="center">
  <a href="https://casebook.up.railway.app"><img src="https://img.shields.io/badge/Live%20App-Casebook-246047?style=flat-square" alt="Casebook live preview"></a>
  <a href="#how-solana-is-used"><img src="https://img.shields.io/badge/Solana-Mainnet-593d8c?style=flat-square&amp;logo=solana" alt="Solana Mainnet"></a>
  <a href="#anadu-and-verified-forensics"><img src="https://img.shields.io/badge/Anadu-Qwen4--35B--A3B%20LoRA-394149?style=flat-square" alt="Anadu fine-tuned Qwen4-35B-A3B LoRA"></a>
  <a href="#formal-math-checks-in-lean-4"><img src="https://img.shields.io/badge/Proofs-Lean%204.36.0-246047?style=flat-square" alt="Lean 4.36.0 formal proofs"></a>
  <a href="#what-you-can-do-today"><img src="https://img.shields.io/badge/Multi--chain-SOL%20%2B%20EVM%20%2B%20BTC%20%2B%20Tron-394149?style=flat-square" alt="Multi-chain Solana, EVM, Bitcoin, and Tron"></a>
  <a href="#what-each-integration-does"><img src="https://img.shields.io/badge/Bridges-CCTP%20%2B%20Relay%20%2B%20Mayan%20%2B%20deBridge%20%2B%20Socket-394149?style=flat-square" alt="Five bridge protocols"></a>
  <a href="#what-each-integration-does"><img src="https://img.shields.io/badge/Pricing-CoinGecko%20%2B%20GeckoTerminal-246047?style=flat-square" alt="CoinGecko and GeckoTerminal pricing"></a>
  <a href="#test-and-verify"><img src="https://img.shields.io/badge/Tests-114%20passing-246047?style=flat-square" alt="114 passing tests"></a>
</p>

<p align="center">
  <a href="#try-the-live-app">Live app</a> ·
  <a href="#workspaces">Workspaces</a> ·
  <a href="#anadu-and-verified-forensics">Anadu</a> ·
  <a href="#on-chain-agent-and-lean-4-kernel-inscription">Inscription</a> ·
  <a href="#what-you-can-do-today">Capabilities</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#how-coingecko-api-is-used">CoinGecko API</a> ·
  <a href="#how-solana-is-used">How Solana is used</a> ·
  <a href="#run-locally">Local setup</a> ·
  <a href="#test-and-verify">Testing</a> ·
  <a href="#scope-and-limits">Scope</a>
</p>

# Casebook

Solana sees relentless daily volume across token launches, DEXs, and DeFi protocols, yet the ecosystem has almost no dedicated onchain investigators. High-profile independent sleuths in crypto have openly declined to take on Solana cases, leaving traders in the trenches and smaller protocol teams with nowhere to turn when a wallet gets drained, a launch is bundled by insiders, or a pool is exploited.

Casebook exists to put forensic capability into every trader's hands. Its autonomous agent, **Anadu**, is powered by a custom Qwen4-35B-A3B model trained and evaluated across ten iterative GPU fine-tuning rounds (with the promoted Round 8 checkpoint achieving a 14/14 pass rate on blind live mainnet investigations), orchestrating 29 live read-only tools across Solana CPI trees, Trench team-bundle & rug scans, CoinGecko Onchain liquidity/FDV intelligence, EVM token drains, five cross-chain bridges, multi-hop flow graphs, clustering, cost-basis PnL, local SQL, incident intake, and off-chain identity checks. You do not need to decode Anchor discriminators by hand or spot spoofed ERC-20 poisoning contracts yourself to follow stolen funds or check a wallet before trading.

Every calculation and timeline check runs through **Lean 4** (`proofs/Casebook.lean`), verifying native lamport conservation, multi-transaction exploit sums, cost-basis totals, and funding slot order directly against finalized receipts. Every run builds a SHA-256 evidence locker, a navigable flow graph, and a numbered report structured for protocol war rooms and white-hat recovery claims. [Formal math checks in Lean 4](#formal-math-checks-in-lean-4)

Bringing real investigative tools to everyday users opens up a healthier meta for Solana: turning routine due diligence and post-incident tracing into verifiable work that protocols and communities can reward through recovery bounties and contributor payouts, making trenching on Solana safer over time. Casebook reads live Solana, Ethereum, Arbitrum, Base, Bitcoin, and Tron mainnets directly from your machine. [Product design](docs/product.md#community-incentives-and-bounty-proofs)

## Try the live app

Open the hosted terminal at **[casebook.up.railway.app](https://casebook.up.railway.app)** (or run `python scripts/serve.py` locally and open [http://127.0.0.1:8787](http://127.0.0.1:8787)). Search directly from the landing command bar, press `/` anywhere in the header, open the **Tools** dropdown, or walk through these four flows:

1. Open **Anadu** and paste any Solana wallet, token mint (CA), program ID, transaction signature, EVM `0x` drain hash, `.sol` SNS name, `.eth` ENS domain, incident screenshot, X/Twitter post URL, or multi-format case file (`.pdf`, `.docx`, `.xlsx`, `.csv`, `.tsv`, `.md`, `.txt`, `.html`, `.canvas`, `.json`, `.casebook.json`)—or connect your Solana wallet via Ed25519 sign-in for persistent wallet-scoped history. Watch Anadu stream its reasoning across live stances and tool calls, verify every evidentiary turn in Lean 4, interrupt with **Stop & Steer** if you want to redirect a lead, send leads back from any canvas node (`Anadu: Trace Outflows` or `Anadu: Attribution`), or toggle **Focus Canvas** to work full-width on the **Live Flow Canvas**.
2. When Anadu completes an investigation, click **Write Full Report** on the response card to synthesize the whole thread into a numbered forensic dossier, a ≤280-character social thread (`1/N ...`), a **Law-Enforcement & Exchange Freeze Dossier** (with extracted CEX hot-wallet deposits & 1-hop deposit-sweep subpoena tables), a downloadable Markdown dossier, or a printable PDF forensic brief backed by SHA-256 receipts and Lean 4 verdicts. Use **Export** on the graph toolbar to download high-DPI PNG images, vector SVG diagrams, Mermaid flowcharts, or JSON Canvas files.
3. Open **Explorer** to view the pre-warmed **Live Network Pulse** (Solana finalized slots, live TPS, epoch progress, Ethereum latest blocks, base fees, and SOL, ETH, and BTC USD prices). Switch to **Trench & Rugger** to scan any Solana token CA for Pump.fun/PumpSwap slot-0 team-wallet bundling, Jito snipe clusters, shared SOL funder rings, Token-2022 traps, and CEX links; click any recent transaction to trace it; jump directly to a UTC incident timestamp window (`around_utc`); dry-run base64 Solana transactions without broadcasting; or paste any identifier into the smart lookup bar to decode Solana CPI trees, EVM ERC-20/NFT transfers and approvals, multi-tx exploit scorecards, program upgrade diffs, or 5-protocol bridges.
4. Open **Alerts**, **SQL**, or **Tools** to manage your wallet-scoped **Analyst Dashboard** (threads, saved SQLite cases, private labels, watchlists, and published Ed25519 proof bundles with `#case/<id>` verification), start background multi-chain breakout and program-upgrade monitors, run `SELECT`-only SQL queries over indexed transfers and events, review historical Spot, Perps, and Prediction market replays, run standalone DefiLlama/GitHub protocol discovery and X post lead extraction, capture local SHA-256 webpage snapshots, or inscribe and verify **Solana On-Chain Inscriptions** (chunked SPL Memo v2 raw-bytes frames for `proofs/Casebook.lean` + Anadu's brain spec, and Arweave/Irys permanent-storage manifests paid in SOL). [Product design](docs/product.md)

### Verify on mainnet

- **Blind cross-chain Solana to Ethereum exploit trace:** On the Dec 11, 2026 Hylo flash-loan exploit, Casebook decoded the attacker program deployment (`3vbBHRPS4mib1Y7DWCV5Y1mDxzSe47Vr7Cqu3snhU7Gc`), verified 7/7 Lean 4 per-mint accounting proofs across two flash-loan rounds, paired the Mayan Swift V2 cross-chain fill (`1,109.889 SOL -> 43.8884 ETH`), decoded Relay Depository `deposit_native` fills, and verified the Squads v4 white-hat bounty memo. [Mayan Solana leg](https://explorer.solana.com/tx/4Q8YuFG241guzDtcq96V61Z959guNa68e2MKPCytjeRPQ6sC8Q9D2S7Y63ywKBbaJvEJeqBtZx6oJfzcnnxBcsWw) · [Ethereum fulfill](https://etherscan.io/tx/0x776d8970358406487ffb27137a017b64bfea2e1ffc1b3f08a8d892543b47ccdb) · [Squads memo](https://explorer.solana.com/tx/RmJ5AgSZvZArboS8oSzopDXuQF3QsaLDdL4hdJwJ2zx5kJDvc2a747N4NKNLWqNz1GiyPgMGfapdMBZwEfz4T2b)
- **Zero-ETH EVM token drain and spoof filtering:** Inspecting a zero-native-ETH Ethereum drain hash directly over JSON-RPC decoded `12.70192571 WBTC` (`transfer(address,uint256)` at block `26,617,463`), followed the two onward split transfers (`6.3 WBTC` at block `26,617,482` and `6.401724 WBTC` at block `26,617,487`), and automatically filtered spoofed Unicode and fake-contract WBTC poisoning decoys. [Ethereum drain receipt](https://etherscan.io/tx/0xbf01878d90c2d483f6bf948b4518267f59421c9f0b89b627b6dd7803f3b478e0)
- **Solana CPI and Lean 4 lamport reconciliation:** Finalized Solana receipts decode outer and nested inner calls, resolve address lookup tables, bind Anchor IDLs to deployment slots, and prove lamport conservation in Lean 4. [Reference PumpSwap receipt](https://explorer.solana.com/tx/ya1EoX4PYj6vh3h5iVnqpXrs1K4tB2u1xsYadxU27kbKzGgfNihLgek1qSU68ws3o4VYsngpGFw4HNGqfbKaoVv)

## Workspaces

The **Home** front door puts global search, live Solana and Ethereum mainnet telemetry, and all 12 forensic workflows behind a single top navigation bar with zero clutter.

![Casebook landing page with global search and live mainnet telemetry](docs/landing.png)

**Anadu** puts the streaming autonomous investigator and the isolated **Live Flow Canvas** side by side. Each new case begins on a clean canvas with 60 fps pan, zoom toward cursor, node dragging, topological auto-layout, double-click counterparty expansion, and visual PNG/SVG exports.

![Casebook Anadu workspace with live flow canvas](docs/investigate.png)

**Explorer** opens on live Solana Mainnet and Ethereum Mainnet blocks plus live CoinGecko API prices, with a single smart lookup bar that routes wallets, transactions, programs, PDAs, `.sol` names, and `.eth` names automatically.

![Casebook Explorer live Solana and Ethereum network pulse](docs/terminal.png)

**Trench & Rugger + CoinGecko Onchain** pairs Solana slot-0 team-bundle and authority checks with live CoinGecko Onchain USD price, DEX pool liquidity, FDV, 24h volume, and automated thin-liquidity risk signals.

![Casebook Solana Trench scanner with live CoinGecko Onchain market and liquidity panel](docs/trench-coingecko.png)

## Anadu and verified forensics

### From a lead to a flow graph and report

Anadu accepts plain English, crypto slang, incident screenshots (OCR + SHA-256 lead extraction), X/Twitter post URLs, naming services (`.sol` on-chain SNS PDAs and `.eth` ENS domains), raw Solana base58 keys, EVM `0x` addresses and hashes, Bitcoin, Tron, URLs, and Discord IDs. It streams its reasoning tokens over Server-Sent Events (`/api/anadu-stream`), executes live read-only tools one step at a time, updates the flow canvas after every read, automatically runs per-turn Lean 4 verification (Solana & EVM balance deltas, split sums, native lamport conservation, and slot chronology) over observed receipts, persists investigation threads per wallet, and cites every fact back to an evidence handle (`[E1]`, `[E2]`, ...). If a remote inference server is unset or paused, Casebook fails over cleanly to its local deterministic multi-hop engine so live tracing still completes. [Agent runner](scripts/anadu_chat.py) · [Tool registry](scripts/anadu_study.py) · [Incident intake](scripts/incident_intake.py) · [Report generator](scripts/report_gen.py)

### Formal math checks in Lean 4

Casebook checks numerical and chronological claims against `proofs/Casebook.lean` using Lean 4.36.0:

- **Lamport conservation:** Verifies closing lamports plus network fee equal opening lamports across finalized receipt accounts (`Casebook.nativeBalancesReconcileIff`).
- **Signed sums and exploit net flows:** Verifies multi-term signed totals, multi-tx exploit extraction by mint, and cost-basis PnL totals to exact atomic units or cents (`Casebook.signedSumVerifiedIff`).
- **Funding slot chronology:** Flags a contradiction when a proposed funding transaction appears in a later finalized slot than its target (`Casebook.fundingChronology`).
- **Market replay checks:** Verifies spot signed flow, perp flow after removing the largest taker, and deduplicated prediction owner counts (`scripts/workflow.py`).

If Lean is not installed locally, Casebook reports `lean_available: false` and keeps all underlying receipts visible. [Lean rules](proofs/Casebook.lean) · [Verification bridge](scripts/verification.py)

### On-chain agent and Lean 4 kernel inscription

Forensic reports and exchange freeze dossiers face a classic auditability challenge: GitHub repositories can be force-pushed, hosted servers can go offline, and AI system prompts or verification scripts can be quietly edited after a verdict is published. Casebook solves this by allowing investigators to **inscribe Anadu's specification and Lean 4 math kernel directly onto Solana mainnet** (`Tools -> Benchmarks -> Solana On-Chain Inscription`).

- **1-tx Anchor Memo (`~0.000005 SOL`):** Writes a permanent, timestamped SHA-256 commitment of Anadu's 29-tool brain specification, `proofs/Casebook.lean`, and LoRA manifest into Solana mainnet history via Solana Labs' official SPL Memo v2 program (`MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr`). Anyone can verify years later which exact investigator and theorem kernel existed at that block height.
- **Direct SPL Memo v2 Lean 4 kernel inscription (`6` txs / `~0.00003 SOL`, or `17` txs / `~0.000085 SOL` with brain spec):** Compresses the full source code of `proofs/Casebook.lean` with `zlib` + Base64 into `<= 500`-byte `CB3` SPL Memo v2 frames with deterministic lossless SHA-256 round-trip verification. Even if GitHub or any server disappears, anyone can pull those transactions from Solana mainnet, reassemble `Casebook.lean` byte-for-byte, and re-verify any `.casebook.json` proof bundle from scratch.
- **Arweave / Irys permanent weight storage (paid in SOL):** Packages the full upload manifest and tags for storing Anadu's `~180 MB` LoRA weights permanently on Arweave/Irys (paid in SOL) and anchoring the permanent `ar://` pointer inside a Solana SPL Memo v2 transaction.
- **Non-custodial wallet signing & live on-chain verification:** Casebook never holds private keys. `POST /api/agent/inscription-tx` builds an unsigned SPL Memo v2 transaction for your connected wallet (`Phantom`, `Solflare`, `Jupiter`, `Backpack`, `OKX`, or Wallet Standard) to review and sign, `POST /api/agent/inscription-broadcast` strictly rejects any non-Memo instruction, and `GET /api/agent/inscription-verify` reads finalized Solana mainnet transactions directly over RPC to confirm on-chain digests. [Inscription packager](scripts/inscribe_agent.py)

### Training and blind mainnet benchmarks

Anadu uses a rank-16 LoRA adapter (`14,254,080` trainable parameters, verified Round 8 tensor SHA-256 `4e0fe3d0f993ae8e31b5f1d1312014a3919a2d2e00c7520c4745348f3aa555f9`) fine-tuned on the pinned `Qwen4-35B-A3B` (`UD-IQ2_XXS`) checkpoint on single NVIDIA T4 (16 GB) and NVIDIA L40S (48 GB) GPUs. All training dialogues use fingerprinted keys disjoint from every blind mainnet evaluation case. A Round 10 candidate trained on 180 expanded-curriculum dialogues passed 11/11 evaluated live mainnet cases but failed the protocol-regression gate (`2/3` early regressions), so Round 8 remains the promoted production checkpoint paired with the 29-tool generalist runtime and per-turn Lean 4 verification loop. For interactive streaming, the verified adapter converts via exact block-diagonal fusion into native CUDA `llama.cpp` format (`16,384`-token context, ~1.5s warm first token and ~48 tok/s on one NVIDIA L4 24 GB GPU). [Training details and reproduction](model/qwen4/README.md) · [Protocol benchmark](model/protocol-benchmark/README.md)

| Benchmark | Cases | Base Qwen4 | Anadu adapter |
| --- | ---: | ---: | ---: |
| Held-out evidence cards | 77 | 23/77 | 53/77 |
| Blind live mainnet study (`scripts/live_study_benchmark.py`) | 14 | 3/6 (new 6) | 14/14 |
| Public protocol regressions | 5 | - | 4/5 |

## What you can do today

| Area | Available in Casebook |
| --- | --- |
| Autonomous agent and reports | Chat naturally with Anadu, upload multi-format case files (`.pdf`, `.docx`, `.xlsx`, `.csv`, `.md`, `.html`, `.canvas`, `.json`, screenshots), inspect streamed reasoning and live tool steps, stop and steer mid-run, trigger Canvas-to-Anadu node actions (`Trace Outflows`, `Attribution`), verify observations automatically with Lean 4, and generate whole-thread forensic dossiers, ≤280-char social threads, Law-Enforcement & Exchange Freeze Dossiers (CEX hot-wallet & 1-hop deposit-sweep tables), Markdown exports, and printable PDF briefs. |
| Solana Trench & Rugger scanner | Scan any Pump.fun, PumpSwap, Raydium, or SPL token mint (`trench_scan.py`) to detect slot-0 team-wallet bundling, Jito snipe clusters, shared SOL funder rings, active mint/freeze/Token-2022 traps, CEX funding/cashout links, and Lean 4 verified bundled supply sums, with one-click Flow Canvas loading. |
| Solana On-Chain Inscription | Cryptographically package, sign, and verify `proofs/Casebook.lean` and Anadu's tool/prompt spec (`inscribe_agent.py`) via chunked Solana SPL Memo v2 raw-bytes frames (`<= 500` UTF-8 bytes/tx) with live mainnet RPC verification and Arweave/Irys manifests paid in SOL. |
| Wallet auth, Analyst Profile (`#profile`), and proof bundles | Sign in with Phantom, Solflare, Jupiter, Backpack, OKX, or any Wallet Standard provider via off-chain Ed25519 challenge-response (`wallet_auth.py`), manage your minimalist wallet-scoped **Analyst Profile (`#profile`)** with past Anadu threads, saved flow canvases, labels, and watchlists, and publish Ed25519-signed `casebook.proof-bundle.v1` artifacts with shareable `#case/<id>` verification links (`proof_bundle.py`). |
| Live network pulse | View pre-warmed Solana finalized slots, TPS, epoch progress, Ethereum head blocks, gas fees, clickable recent transactions, and live SOL/ETH/BTC prices in Explorer. |
| Solana CPI, simulator, and program auditing | Decode nested CPI trees, address lookup tables, Anchor IDLs bound to deployment slots, upgrade diffs, executable SHA-256 hashes, verified builds, raw Anchor PDAs, Token-2022 extensions, UTC incident-window history (`around_utc`), and non-broadcast base64 transaction simulation. |
| Multi-tx exploit scorecard | Aggregate 1 to 15 finalized Solana signatures to separate pool burns, attacker extraction, flash-loan lenders, and validator tips with Lean 4 per-mint proofs. |
| Multi-chain EVM, Bitcoin, and Tron | Decode EVM receipts over JSON-RPC (ERC-20 and ERC-721 transfers, unlimited approvals, `ApprovalForAll`, WETH wraps, 4-byte selectors, gas fees, USD estimates), inspect Bitcoin UTXOs and Tron accounts, and filter Unicode homoglyphs and fake-contract spoof tokens. |
| Cross-chain bridge tracking | Resolve Solana to EVM bridge transfers across Circle CCTP V2, Relay Depository (`deposit_native` IDL), Mayan Swift and Wormhole, deBridge DLN, and Socket V3. |
| Navigable flow graph and auto-trace | Run 1 to 3 hop chronological BFS tracing across Solana and EVM (including ERC-20 token drains), toggle full-width **Focus Canvas** mode, auto-layout nodes, filter Jito tips and poisoning dust, and export PNG, SVG, Mermaid, and JSON Canvas v1.0. |
| Entity and program clustering | Cluster Solana wallets and programs by shared upgrade authority, shared SOL funder, and shared fee payer while isolating public bridge and router infrastructure. |
| Cost-basis PnL and delegate audit | Compute FIFO, LIFO, and average-cost realized and unrealized PnL with missing-basis flags and Lean 4 checks, plus read-only SPL and Token-2022 active delegate and close-authority audits. |
| SQL analytics and monitors | Query indexed local SQLite tables with `SELECT`-only SQL, run background Solana and EVM breakout and program-upgrade monitors with optional HTTPS webhooks, and inspect classified multi-wallet feeds. |
| Market replays | Inspect Spot, Perps, and Prediction captures with LangGraph participant ranking, SOL benchmark comparisons, and Lean 4 flow checks. |
| Incident intake, identity, net intel, and snapshots | Extract leads from uploaded/pasted incident screenshots (OCR + SHA-256), fetch public X/Twitter incident posts, discover protocol contracts and 7d TVL deltas via DefiLlama & GitHub, resolve on-chain `.sol` SNS PDAs, `.eth` ENS names, GitHub profiles, Discord Snowflake timestamps, RDAP/DoH/ASN telemetry, Wayback CDX captures, and local SHA-256 webpage snapshots. |

## Architecture

[![Casebook architecture. The browser terminal connects via REST and SSE to the local Python server, Anadu Qwen4 agent, native forensic engines, Lean 4 verifier, live chain RPCs, and local SQLite provenance stores.](docs/architecture.png)](docs/architecture.svg)

[Full-size SVG](docs/architecture.svg) · [Technical documentation](docs/architecture.md) · [Mermaid overview](docs/architecture.mmd)

`scripts/serve.py` runs locally on `127.0.0.1` with a strict `Host` header check, auto-loads `.env`, pre-warms live Solana and Ethereum blocks at boot, and coordinates both the Anadu SSE stream and 45+ read-only forensic endpoints. Numerical and slot-order claims route to `proofs/Casebook.lean`, while cases, published proof bundles, wallet archives, program upgrade snapshots, and monitor alerts persist locally under `~/.casebook/`. [Server routes](scripts/serve.py) · [Graph engine](scripts/graph_engine.py) · [SQL studio](scripts/sql_studio.py)

## How CoinGecko API is used

CoinGecko API data is a core pillar of Casebook's live market telemetry, token due diligence, portfolio valuation, and autonomous agent reasoning — attributed to [CoinGecko API](https://www.coingecko.com/en/api) everywhere it appears:

- **Anadu Autonomous Agent (`coingecko_token` tool & `/api/coingecko/token`):** Queries CoinGecko Pro Onchain API (`/onchain/networks/solana/tokens/{mint}?include=top_pools`, cascading cleanly to CoinGecko's public Onchain API) to pull live Solana token USD price, FDV, market cap, 24h volume, total DEX pool reserve liquidity, top Raydium/PumpSwap/Orca/Meteora pools, and automated thin-liquidity / liquidity-to-FDV rug-risk flags. [portfolio.py](scripts/portfolio.py) · [anadu_study.py](scripts/anadu_study.py)
- **Solana Trench & Rugger Scanner (`trench_scan.py`):** Enriches every Pump.fun / PumpSwap / SPL launch scan with live CoinGecko Onchain price, pool liquidity, FDV, and 24h DEX volume alongside slot-0 team-bundle detection and Lean 4 bundle sum verification. [trench_scan.py](scripts/trench_scan.py)
- **Live Network Pulse (`network_pulse.py`):** Powers real-time SOL, ETH, and BTC USD prices and 24h changes in the Explorer terminal via CoinGecko `/simple/price` with stale-while-revalidate caching. [network_pulse.py](scripts/network_pulse.py)
- **Solana Portfolio & Cost-Basis Valuation (`portfolio.py`, `pnl_engine.py`):** Values observed native SOL, SPL, and Token-2022 balances across `/simple/price` and `/onchain/simple/networks/solana/token_price/{mints}` (cascading `COINGECKO_PRO_API_KEY` → `COINGECKO_DEMO_API_KEY` → public CoinGecko Onchain) for exact USD drain sizing and Lean 4 cent-reconciled PnL. [portfolio.py](scripts/portfolio.py) · [pnl_engine.py](scripts/pnl_engine.py)
- **Historical Spot Replay Benchmarks (`collect.py`):** Uses CoinGecko historical market charts to benchmark token-versus-SOL performance across captured Spot market replays. [collect.py](scripts/collect.py)

## How Solana is used

Solana investigations break on tools built for simple account-to-account transfers. A single Solana exploit transaction routinely packs dozens of nested CPI calls across multiple programs, address lookup tables, temporary token accounts, Token-2022 extensions, and upgradeable BPF loaders whose published Anchor IDL may have changed after the incident slot.

Casebook integrates deeply with Solana mainnet across both read and verifiable on-chain write workflows:

- **Finalized Solana RPC Forensics & Anchor IDL Binding:** Decodes outer and nested CPI execution trees, resolves Address Lookup Tables, binds Anchor IDLs to historical deployment slots in `~/.casebook/programs.sqlite3`, resolves `.sol` SNS owners directly from on-chain PDAs, indexes closed/active token accounts in `~/.casebook/wallets.sqlite3`, and proves lamport conservation and multi-tx exploit sums in Lean 4 (`proofs/Casebook.lean`). [solana_trace.py](scripts/solana_trace.py) · [programs.py](scripts/programs.py) · [exploit_scorecard.py](scripts/exploit_scorecard.py)
- **Solana Trench & Launch Bundling Scanner:** Derives Pump.fun bonding-curve PDAs, decodes slot-0 launch buyers, flags Jito tips, shared SOL funders, and Token-2022 traps, and proves bundled supply sums in Lean 4. [trench_scan.py](scripts/trench_scan.py)
- **Non-Custodial Solana Wallet Auth & Analyst Profile (`#profile`):** Connects Phantom, Solflare, Jupiter, Backpack, OKX, or any Wallet Standard provider via off-chain Ed25519 challenge-response (`wallet_auth.py`) to persist wallet-scoped threads, flow canvases, watchlists, and Ed25519-signed `#case/<id>` proof bundles. [wallet_auth.py](scripts/wallet_auth.py)
- **Tamper-Proof On-Chain Inscription (SPL Memo v2):** Builds non-custodial unsigned Solana transactions targeting Solana Labs' official SPL Memo v2 program (`MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr`) so investigators can permanently inscribe Anadu's SHA-256 fingerprint (`~0.000005 SOL`) and raw compressed `proofs/Casebook.lean` chunks directly onto Solana mainnet — and verify finalized inscription signatures live over Solana RPC (`GET /api/agent/inscription-verify`). [inscribe_agent.py](scripts/inscribe_agent.py)
- **Cross-Chain Solana Bridge Exit Tracking:** Follows proceeds leaving Solana via Circle CCTP V2, Relay Depository (`deposit_native` IDL), Mayan Swift, deBridge DLN, and Socket V3 directly onto Ethereum, Arbitrum, and Base. [bridge_agg.py](scripts/bridge_agg.py)

## Technology stack

| Layer | Technology | Location |
| --- | --- | --- |
| Interface | Vanilla HTML, CSS, JavaScript, inline SVG canvas and PNG/SVG export | [web/](web/) |
| Local API and engines | Python 3.12+, `ThreadingHTTPServer`, SSE streaming, `solders`, SQLite | [scripts/](scripts/) |
| Formal verification | Lean 4.36.0 (`Casebook.lean`) and LangGraph replay workflow | [proofs/](proofs/) · [scripts/verification.py](scripts/verification.py) |
| Agent model | Fine-tuned `Qwen4-35B-A3B` rank-16 LoRA (`UD-IQ2_XXS`), served via CUDA `llama.cpp` or OpenAI-compatible API | [model/qwen4/](model/qwen4/) · [scripts/anadu_study.py](scripts/anadu_study.py) |

## What each integration does

| Integration | Role | Source |
| --- | --- | --- |
| Solana JSON-RPC | Finalized receipts, CPI traces, SPL/Token-2022 inventories, program deployments, `.sol` SNS PDAs, and live block pulse. Accepts dedicated RPC via `CASEBOOK_SOLANA_RPC` with automatic failover to public mainnet RPC on HTTP 401/403. | [evidence.py](scripts/evidence.py) · [solana_trace.py](scripts/solana_trace.py) |
| EVM JSON-RPC, Etherscan V2, and Blockscout | RPC-first EVM ERC-20/721 transfer and approval decoding, selector resolution, USD estimates, live Ethereum block pulse, and full wallet history via `ETHERSCAN_API_KEY` or Blockscout fallback. | [multichain.py](scripts/multichain.py) · [network_pulse.py](scripts/network_pulse.py) |
| CoinGecko and GeckoTerminal | Live SOL/ETH/BTC market pulse, Solana portfolio valuation, and historical Spot replay benchmarks. Cascades `COINGECKO_PRO_API_KEY` -> `COINGECKO_DEMO_API_KEY` -> public CoinGecko/GeckoTerminal -> DexScreener fallback. | [portfolio.py](scripts/portfolio.py) · [network_pulse.py](scripts/network_pulse.py) · [collect.py](scripts/collect.py) |
| Bridge APIs and on-chain IDLs | Cross-chain leg tracking across Circle CCTP V2 Iris, Relay Depository, Mayan Swift, deBridge DLN, and Socket V3. | [bridge_agg.py](scripts/bridge_agg.py) · [cctp.py](scripts/cctp.py) |
| Bitcoin, Tron, and native OSINT | Mempool.space, Blockstream, and Blockchain.info UTXO failover, TronGrid accounts, DefiLlama & GitHub protocol discovery, public X post extraction, ENS RPC, GitHub API, Discord Snowflake decoding, RDAP/DoH/ASN, Wayback CDX, and local SHA-256 webpage snapshots. | [multichain.py](scripts/multichain.py) · [incident_intake.py](scripts/incident_intake.py) · [native_osint.py](scripts/native_osint.py) · [web_archive.py](scripts/web_archive.py) |
| Velocity and Jupiter Predict | Historical taker fills and sampled prediction position histories powering local market replays and market training examples. | [collect.py](scripts/collect.py) · [market.py](scripts/market.py) |

## Run locally

Use Python 3.12 or newer.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts/serve.py
```

On macOS or Linux, use `.venv/bin/python`. Open [http://127.0.0.1:8787](http://127.0.0.1:8787).

### Optional `.env` settings

Copy [`.env.example`](.env.example) to `.env` (gitignored). `scripts/serve.py` loads `.env` automatically on startup without overwriting variables already set in your shell:

- **Dedicated RPC endpoints:** `CASEBOOK_SOLANA_RPC`, `CASEBOOK_ETHEREUM_RPC`, `CASEBOOK_ARBITRUM_RPC`, and `CASEBOOK_BASE_RPC`
- **Explorer and market pricing keys:** `ETHERSCAN_API_KEY`, `COINGECKO_PRO_API_KEY`, and `COINGECKO_DEMO_API_KEY`
- **Remote Anadu endpoint (optional):** `ANADU_API_URL`, `ANADU_MODEL`, and `ANADU_API_KEY`

To enable Lean 4 verification, install Lean 4 from [lean-lang.org/install](https://lean-lang.org/install/) and run `lean --version` inside `proofs/`, or set `CASEBOOK_LEAN` to your local `lean` binary.

## Test and verify

Run the automated test suite from the repository root (works without deployment credentials):

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s test
```

All 114 unit tests pass with Lean 4 enabled. You can also verify the pinned training dataset hashes and live mainnet benchmark preflight:

```powershell
.\.venv\Scripts\python.exe scripts/train_qwen4.py verify-data
.\.venv\Scripts\python.exe scripts/live_study_benchmark.py --preflight
```

## Scope and limits

- Public RPC endpoints rate-limit wallets with tens of thousands of historical transactions; set `CASEBOOK_SOLANA_RPC` and `ETHERSCAN_API_KEY` in `.env` for deep archival wallets.
- Entity attribution combines verified on-chain declarations, canonical token registries, behavioral clustering leads, and your local private labels; Casebook does not bundle a proprietary centralized-exchange KYC database.
- Launch coordination signals are derived from finalized slot, signer, fee-payer, and funding receipts; private relay bundle membership remains unresolved without an external bundle record.
- Shielded privacy-protocol legs are recorded at their public entry and exit points and left unresolved across the shielded pool.

## Repo layout

| Path | Contents |
| --- | --- |
| [web/](web/) | Terminal UI, live flow canvas, coin pulse, and report viewer |
| [scripts/](scripts/) | Local API server, Anadu agent, forensic engines, training and benchmark CLI |
| [proofs/](proofs/) | Pinned Lean 4.36.0 toolchain and formal verification theorems (`Casebook.lean`) |
| [model/](model/) | Frozen market replay fills, protocol benchmarks, case artifacts, and Qwen4 training records |
| [test/](test/) | 114 unit and Lean 4 integration tests covering every engine |
| [docs/](docs/) | Banner, architecture diagrams, live UI captures, architecture spec, and product design |

## License

Casebook is available under the [MIT License](LICENSE).
