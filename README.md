# Solana Casebook

[Local setup](#run-locally) · [Program study](#study-a-program) · [Agent training](#agent-training-and-evaluation) · [Lean verification](#verify-evidence-with-lean) · [Product design](docs/product.md) · [CoinGecko](#how-coingecko-api-is-used) · [Solana](#how-solana-is-used)

Casebook is a Solana analytics terminal for market researchers and investigators. Its agent, **anadu**, works with Solana receipts and market evidence. Open a wallet or transaction to review its observed transfers, counterparties, and receipts. The market replay lets you test an explanation against historical fills and export a sourced brief.

![Casebook wallet investigation](docs/investigate.png)

## Run locally

Use Python 3.12 or newer. Run these PowerShell commands from the project folder. On macOS or Linux the virtual environment executable is `.venv/bin/python`.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts/serve.py
```

Open [Casebook on localhost](http://127.0.0.1:8787). The **Investigate** workspace opens a recorded funding trace. Select a transfer or counterparty, inspect its source receipt, then open the counterparty as a new subject. Paste an address to page through finalized mentions served by Solana mainnet. **Watch address** continues while the workspace is open, and **Positions** checks Kamino's reported lending and liquidity snapshots. Token-account-only activity may be outside the selected address history. The [offline view](web/index.html) includes the recorded trace and market replays.

1. Open **Market replay → Spot**. Across 40 STRN/SOL fills spanning eight seconds, 16 of 17 reported senders traded on both sides. Buys exceeded sells by $52.50 on $17,060.05 of turnover. In the preceding aligned hour, STRN fell 16.71% in USD, SOL fell 1.46%, and STRN fell 15.47% when measured in SOL. Expand the source fills and benchmark prices to check each observation.
2. Switch to **Perps** to see how much of the BTC-PERP taker imbalance remains after removing the largest subaccount. **Prediction** counts sampled position owners on the contract with the most captured turnover. **Save brief** exports a readable Markdown note with sources and receipts. **Export replay** includes the raw fill identifiers and recorded outcomes in JSON.
3. Select **Check with anadu** to refresh the participant ranking and check the replay evidence. **View address activity** searches the full capture for the selected address through the replay cutoff. Clear the cutoff to include later records. **Reveal recorded outcome** compares the participant's priority with the next recorded fills.
4. A transaction receipt exposes its signers and transfer accounts. In **Connections**, choose **View captured trace** to inspect six observed transfers. Choose **Trace funding** to query the same addresses and reference transaction on mainnet. Each funding source also opens in the address search.

![Casebook spot market replay](docs/terminal.png)

## Read a wallet portfolio

`python scripts/portfolio.py ADDRESS` returns finalized SOL, SPL and Token-2022 balances. It groups token accounts by mint and attaches a CoinGecko or GeckoTerminal USD quote to each priced asset. The priced subtotal covers wallet assets with a quote. Positions reported by Kamino appear separately. The local server exposes the same report at `/api/portfolio?address=ADDRESS`.

Load `COINGECKO_PRO_API_KEY` into the process and add `--analytics` to request CoinGecko's indexed Solana wallet balances and PnL. These views include the provider's scope and timestamps where supplied. The wallet endpoints require Analyst access or above. [Wallet balances](https://docs.coingecko.com/reference/wallet-token-balances) · [Wallet PnL](https://docs.coingecko.com/reference/wallet-pnl) · [Token pricing](https://docs.coingecko.com/reference/tokens-data-contract-addresses)

Large RPC inventories can exceed the local response limit. The report keeps independently observed balances visible and marks that inventory unavailable. CoinGecko's indexed report can still be requested for the same wallet.

## Index wallet history

`python scripts/wallet_archive.py ADDRESS --pages 10 --receipts 30` advances a local archive. Repeat to resume signature pagination and retry unresolved receipts. It discovers current SPL and Token-2022 accounts and follows older accounts identified in indexed receipts. The result includes observed transfer counterparties and one sample receipt for each, alongside signature and receipt coverage.

Set `CASEBOOK_SOLANA_RPC` to an archive-capable Solana RPC for older receipts. The default database is `~/.casebook/wallets.sqlite3`. The local server reads it at `/api/address-archive?address=ADDRESS&offset=0`. Exhausted cursors describe the provider's results for the discovered addresses. Closed token accounts can be absent from both the current inventory and the available receipts.

## Study a program

Inspect a mainnet program address or reconstruct a finalized receipt from the command line. The same functions are available under `/api/program?program=PROGRAM_ADDRESS` and `/api/trace?signature=SIGNATURE` on the local server.

```powershell
python scripts/programs.py PROGRAM_ADDRESS
python scripts/programs.py PROGRAM_ADDRESS --watch 60
python scripts/solana_trace.py SIGNATURE
python scripts/solana_trace.py SIGNATURE --program PROGRAM_ADDRESS
```

The program study reads deployment metadata and executable hashes at a finalized slot. It looks for an onchain Anchor interface and uses the verified-build registry to find a source commit when its executable hash agrees with mainnet. Deployment observations are kept in `~/.casebook/programs.sqlite3`. Set `CASEBOOK_PROGRAM_STORE` to use a different file. Each study rechecks mainnet and marks an interface for review if it was seen on an earlier deployment. The watch command keeps checking while it runs and emits changes, read failures, and recoveries as JSON lines. [Anchor IDL discovery](https://github.com/solana-foundation/anchor/blob/v0.30.1/lang/src/idl.rs) · [Verified builds](https://github.com/otter-sec/solana-verify)

The trace returns the outer instructions and recorded inner calls, account roles from the message header, resolved lookup-table addresses, available program logs, and observed SOL and token balance changes. Published interfaces can supply instruction names, argument values and declared account roles. Their deployment binding remains unverified. Earlier receipts and receipts in the upgrade slot retain raw instruction evidence when the current interface cannot be applied. [Solana transaction metadata](https://solana.com/docs/rpc/json-structures)

The Anadu study command accepts a saved adapter directory or ZIP and uses the CUDA and Qwen4 runtime. The model can request a published interface, recent signatures, individual instruction paths, or directory listings and file excerpts from a verified source commit. Replies carry references to the observations retrieved in that run. Older adapter exports can declare the model without recording its training revision. The command reports whether the export recorded that revision.

```powershell
python scripts/anadu_study.py --adapter PATH_TO_ADAPTER --program PROGRAM_ADDRESS "Explain the observed program actions and their asset movements."
```

The live study benchmark checks a receipt from before a token-program upgrade, a token debit and credit, and a nested swap. Evidence preflight calls Solana directly and checks the expected facts. The model run starts from a signature and earns a pass by returning the right facts and citing a read that contains them.

```powershell
python scripts/live_study_benchmark.py --preflight
python scripts/live_study_benchmark.py --base
python scripts/live_study_benchmark.py --adapter PATH_TO_ADAPTER
```

## Check bridge, launch and address evidence

| Command | Evidence returned |
| --- | --- |
| `python scripts/cctp.py SIGNATURE --destination EVM_TX_HASH` | Circle CCTP V2 message from Solana and a matching finalized Ethereum, Arbitrum or Base event. Instead of a receipt hash, supply `--blocks FIRST LAST` for a bounded nonce search. |
| `python scripts/launch_cohorts.py MINT ANCHOR_SIGNATURE` | Acquisitions in the selected mint window and groups linked by a slot, fee payer, signer or earlier SOL funder. Add `--funding SIGNATURE` to include a funding receipt. These signals leave relay bundle membership unresolved. |
| `python scripts/attribution.py ADDRESS` | Published address labels for the registered programs and mint, checked against account type at a finalized slot. |

The local server exposes `/api/bridge`, `/api/launch`, and `/api/attribution`. [Circle messages](https://developers.circle.com/api-reference/cctp/all/get-messages-v2) · [Circle deployments](https://developers.circle.com/cctp/references/contract-addresses)

## Verify evidence with Lean

Install Lean 4 and run `lean --version` from the `proofs` directory to load the pinned toolchain. The server finds `lean` on `PATH`. To use a specific executable, set `CASEBOOK_LEAN` in the process that starts `scripts/serve.py`. [Lean installation](https://lean-lang.org/install/)

- Open a finalized signature in **Investigate** to see the receipt. When all account balances and the network fee are present, Lean checks whether closing lamports plus the fee equal opening lamports across the recorded accounts.
- Open **Tools → Connections → Check a proposed funding link** and enter two successful finalized transaction signatures. A proposed source in a later slot contradicts the link. A source in the same or an earlier slot leaves the link unresolved by this rule.

LangGraph loads the receipts before calling the checked rules in `proofs/Casebook.lean`. The proof applies to the decoded receipt inputs. If Lean is unavailable, the application reports that status and keeps the underlying receipts visible. [Lean rules](proofs/Casebook.lean)

**Check with anadu** checks the replay cutoff and the market's calculation. Lean checks the net spot flow or the perp flow after excluding the selected taker to the cent. For prediction, it checks the count of distinct sampled owners for the selected contract. **Export replay** includes the verdicts, theorems, and fill IDs.

In the protocol benchmark, anadu can ask Lean to check a transfer total, an account balance change, or a visible transfer path before answering. The checker resolves each citation against receipts read during that investigation. A verified path establishes account and asset continuity in observed execution order. Same-slot transfers in different receipts leave order unresolved. [Proof-backed protocol benchmark](model/protocol-benchmark/README.md)

## Agent training and evaluation

The spot, perps, and prediction fills behind the market replay supply **38 of the 153 examples** used to train anadu's Qwen4 adapter. The market exercises ask the agent to calculate signed spot flow, measure perp flow after excluding the largest taker, and deduplicate prediction position owners. They also ask what remains unresolved when the capture lacks evidence about control, position changes, or venue-wide activity. The rest of the training set draws on public Solana receipts and case replays. [Captured fills](model/fills.json.gz) · [Agent training data and replay reproduction](model/qwen4/README.md#market-replay-data)

The extended run completed 39 optimizer steps on one NVIDIA Tesla T4 with 16 GB GDDR6 VRAM. The training workflow verifies dataset fingerprints, fits the adapter, and compares base and adapted answers. [Training setup and results](model/qwen4/README.md) · [Protocol investigation benchmark](model/protocol-benchmark/README.md)

## How CoinGecko API is used

Spot collection discovers PumpSwap pools and retrieves their reported fills through GeckoTerminal. These fills supply the agent's spot exercises, address lookup, and the two-sided turnover calculation. The spot brief uses CoinGecko's historical SOL/USD series and GeckoTerminal pool candles to determine whether the token outperformed holding SOL.

For an Analyst capture, set `COINGECKO_PRO_API_KEY` in the invoking process and pass `--pro` to the collectors. The reference capture uses public endpoints. [Example environment file](.env.example)

The benchmark pairs completed minute-candle closes with SOL/USD observations at the exact same timestamps, one hour apart. The later pair must fall within five minutes of the replay cutoff. Dividing the token's USD price ratio by SOL's USD price ratio gives its return in SOL. The saved observations include retrieval time and source URLs. [CoinGecko historical prices](https://docs.coingecko.com/demo/reference/coins-id-market-chart-range) · [Pool OHLCV](https://docs.coingecko.com/demo/reference/pool-ohlcv-contract-address) · [GeckoTerminal](https://www.geckoterminal.com)

## How Solana is used

This prototype queries bounded address history. The live inspector reads finalized mainnet transactions and decodes native SOL and supported SPL transfers, including inner instructions. It identifies the fee payer and signers from the transaction. The funding trace scans up to six address-history entries per branch, up to 24 per query across one to three hops. Each hop must precede the previous hop's slot. The sample-based address search accepts participants, public transfer endpoints and funding sources. Labeled roles, times and evidence links let the next researcher retrace a result.

## Architecture

| Layer | Source and use |
|---|---|
| Interface | Static HTML, CSS and JavaScript for wallet investigation and market replay. |
| Local API | Python reads finalized Solana activity, assembles evidence and serves the interface. |
| Verification | Lean checks receipt and replay claims using scoped evidence from the analysis workflow. |
| Perps | Velocity's public data API. Training uses reported taker fills and preserves the subaccount role. |
| Prediction | Jupiter Predict public history. Training uses reported filled orders with their recorded signatures and slots. The brief groups YES and NO fills by contract. |
| Evidence workflow | Local LangGraph ranks replay participants and attaches the observed evidence at the cutoff. The underlying fills also supply Qwen4's market training examples. |

## Data attribution

On-chain spot data provided by GeckoTerminal. The SOL price benchmark is powered by CoinGecko API. Velocity and Jupiter provide venue-specific execution data. Receipts come from Solana mainnet. [GeckoTerminal](https://www.geckoterminal.com) · [CoinGecko API](https://www.coingecko.com/en/api) · [Velocity](https://docs.velocity.exchange/developers/data-api) · [Jupiter](https://developers.jup.ag/docs/prediction/position-data) · [Solana explorer](https://explorer.solana.com/)
