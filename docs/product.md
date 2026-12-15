# Casebook product design

Casebook is a Solana and cross-chain forensic terminal for security researchers, protocol responders, market analysts, and on-chain investigators. Every workflow starts from a public identifier (a Solana or EVM address, transaction hash, program ID, PDA, `.sol` or `.eth` name, URL, or natural-language question) and ties findings back to verifiable receipts, SHA-256 hashes, and Lean 4 checks.

## Workspaces

| Workspace | What an analyst does there |
| --- | --- |
| Anadu & Canvas | Chat with Anadu in plain language, upload multi-format case files (`.pdf`, `.docx`, `.xlsx`, `.csv`, `.md`, `.html`, `.canvas`, `.json`, screenshots) or paste an X post URL, watch 5-stance live reasoning and per-turn Lean 4 proofs, interrupt and steer mid-run, trigger Canvas-to-Anadu node actions (`Anadu: Trace Outflows`, `Anadu: Attribution`), toggle full-width **Focus Canvas** mode, persist threads, export Law-Enforcement & Exchange Freeze Dossiers, and publish Ed25519-signed proof bundles or printable PDF briefs. |
| Explorer | Monitor live Solana and Ethereum blocks plus CoinGecko API SOL/ETH/BTC prices on arrival. Switch to **Trench & Rugger** to check any Solana mint (CA) for Pump.fun/PumpSwap slot-0 team-wallet bundling, Jito snipe clusters, shared SOL funders, Token-2022 traps, live CoinGecko Onchain pool liquidity/FDV/24h volume & thin-liquidity flags, CEX links, and Lean 4 bundled supply proofs; or paste any wallet, transaction, program, PDA, `.sol`, or `.eth` name into one smart bar to inspect Solana CPI trees, jump directly to a UTC incident window (`around_utc`), dry-run base64 Solana transactions without broadcasting, decode EVM ERC-20/NFT transfers and approvals, run multi-tx exploit scorecards, program upgrade diffs, 5-protocol bridges, and wallet clusters. |
| Workspace, `#profile` & `#case` | Sign in with Phantom, Solflare, Jupiter, Backpack, OKX, or any Wallet Standard provider via Ed25519 challenge-response, review past activity in your minimalist **Analyst Profile (`#profile`)** (threads, saved SQLite canvases, private labels, watchlists, and signed proof bundles), run background multi-chain breakout and upgrade monitors, read classified multi-wallet feeds, query indexed tables with SQL, review Spot/Perps/Prediction market replays, run DefiLlama/GitHub protocol discovery, X post lead extraction, identity/network/Wayback/SHA-256 webpage snapshots, sign and verify Solana SPL Memo v2 & Arweave/Irys agent inscriptions directly against mainnet RPC, and verify `#case/<id>` `.casebook.json` proof bundles with CEX freeze target tables. |

## Evidence standards

### Roles and attribution

A wallet can act as a fee payer, transaction signer, program upgrade authority, token-account owner, spender, or venue subaccount. Casebook separates cryptographic facts (finalized signatures, matching upgrade authorities, Lean 4 conservation proofs) from behavioral leads (shared funders, same-slot fills, fee-payer overlaps) and private analyst labels. Real-world attribution requires independent off-chain evidence. For privacy protocols, Casebook records the visible public legs and treats shielded links as unresolved.

### Noise and spoof filtering

Real exploit and drain traces contain vanity address-poisoning dust, Jito tip accounts, and scam ERC-20 contracts impersonating canonical tickers (`WBTC`, `USDC`, `USDT`, `WETH`) through Unicode homoglyphs or non-canonical contract addresses. Casebook detects and isolates these decoys automatically during single-transaction inspection and multi-hop graph tracing.

### Formal math verification

Floating-point math and language-model estimates introduce silent rounding errors on 9-decimal lamports, 8-decimal WBTC, and multi-round flash-loan loops. Casebook sends lamport conservation, multi-tx exploit sums, cost-basis PnL totals, and slot chronology checks to Lean 4 (`proofs/Casebook.lean`).

### Reproducible artifacts

Saved cases, Anadu investigation threads, private labels, and watchlists store `owner_wallet`-scoped graph geometry, SHA-256-hashed observations, Lean 4 verdicts, and webpage snapshots in `~/.casebook/cases.sqlite3`. Analysts can export PNG images, SVG diagrams, Mermaid flowcharts, JSON Canvas v1.0 files, CSV PnL ledgers, ≤280-character numbered social threads, Markdown dossiers, and printable PDF forensic briefs.

## Investigation domains

| Domain | Questions supported | Primary evidence |
| --- | --- | --- |
| Exploits and drains | Which program or authority was used? Which ERC-20 or SPL tokens moved in a zero-native-ETH drain? Were unlimited approvals or spoofed tokens involved? Where did downstream splits go? | Finalized Solana CPI trees, Anchor IDLs at deployment slots, EVM `Transfer`/`Approval`/`ApprovalForAll` logs, Lean 4 exploit scorecards, and multi-hop ERC-20/SOL auto-trace. |
| Cross-chain exits | Which bridge moved funds off Solana onto Ethereum, Arbitrum, or Base, and which destination wallet received the fill? | Circle CCTP V2 attestations, Relay Depository Anchor `deposit_native` logs, Mayan Swift and Wormhole, deBridge DLN, and Socket V3. |
| Launchpads and trench bundling | Which fresh wallets bundled slot-0 buys on Pump.fun/PumpSwap, do they share a Jito tip or SOL funder ring, are mint/freeze/Token-2022 traps active, and did any CEX fund the deployer? | Finalized launch-window receipts, bonding-curve PDA derivation, backward SOL funding rings, CEX attribution, Lean 4 bundled supply sum proof, and wallet/program clustering. |
| Spot, perps, and prediction replays | Was volume two-sided wash turnover or net buying? How much perp imbalance remains without the largest subaccount? Which owners drove prediction volume? | Historical GeckoTerminal and CoinGecko price benchmarks, Velocity taker fills, Jupiter Predict histories, LangGraph ranking, and Lean 4 replay checks. |
| Off-chain provenance | When was a Discord ID created? What did a webpage display before edits or deletion? Which ASN and DNS records back a domain? | On-chain `.sol` SNS PDAs, `.eth` ENS records, Discord Snowflake timestamps, Wayback CDX captures, local SHA-256 webpage snapshots, and RDAP/DoH/ASN telemetry. |

## Minimum provenance record

| Record | Required fields |
| --- | --- |
| On-chain receipt | Chain, slot or block, UTC timestamp, signature or hash, instruction path or log index, program or contract, asset, exact atomic amount, participants and roles. |
| Formal check | Lean 4 theorem name, exact integer inputs, verdict (`verified`, `reconciled`, `contradicted`, or `unresolved`). |
| Market observation | Provider (`CoinGecko Pro`, `CoinGecko Demo`, `CoinGecko Public`, `GeckoTerminal`, or `DexScreener`), retrieval time, source URL, quote currency. |
| Case artifact | SHA-256 digest, source URL or tool request, observation timestamp, and distinction between confirmed receipt and lead. |

## Community incentives and bounty proofs

Solana has far more active wallets and launches than full-time onchain sleuths, and several well-known independent investigators have declined to cover Solana incidents. Lowering the technical barrier with Anadu lets regular traders, researchers, and protocol contributors investigate rugs, snipes, and drains themselves.

To sustain that behavior beyond volunteer effort, Casebook packages every investigation as a verifiable proof bundle (SHA-256 receipt locker, Lean 4 accounting verdicts, flow canvas, and numbered report). That format maps directly onto three incentive paths planned on top of the local terminal:

1. **Protocol recovery bounties:** Exploited teams publish bounty terms (such as a percentage of recovered funds) and verify contributor submissions against SHA-256 receipts and Lean 4 loss scorecards instead of unverified social threads.
2. **Pre-trade warning pools:** Community analysts who flag fresh drainer contracts, active SPL delegate traps, or bundled cabal launches with reproducible evidence build verifiable investigator reputation and earn pooled tip splits.
3. **Verifiable case publishing:** Shared reports keep confirmed receipts separated from leads so contributors are credited for accurate traces while reducing false accusations.
