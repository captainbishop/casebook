# Solana Casebook

[Local setup](#run-locally) · [Lean verification](#verify-evidence-with-lean) · [Training results](#training-results) · [Product design](docs/product.md) · [CoinGecko](#how-coingecko-api-is-used) · [Solana](#how-solana-is-used)

Casebook is a Solana analytics terminal for market researchers and investigators. Open a wallet or transaction to review its observed transfers, counterparties, and receipts. The market replay lets you test an explanation against historical fills and export a sourced brief.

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
3. Run the model and select a participant. **View address activity** searches the full capture for that exact address through the replay cutoff. Clear the cutoff to include later records. **Reveal recorded outcome** compares the model's priority with the next recorded fills.
4. A transaction receipt exposes its signers and transfer accounts. In **Connections**, choose **View captured trace** to inspect six observed transfers. Choose **Trace funding** to query the same addresses and reference transaction on mainnet. Each funding source also opens in the address search.

![Casebook spot market replay](docs/terminal.png)

## Verify evidence with Lean

Install Lean 4 and run `lean --version` from the `proofs` directory to load the pinned toolchain. The server finds `lean` on `PATH`. To use a specific executable, set `CASEBOOK_LEAN` in the process that starts `scripts/serve.py`. [Lean installation](https://lean-lang.org/install/)

- Open a finalized signature in **Investigate** to see the receipt. When all account balances and the network fee are present, Lean checks whether closing lamports plus the fee equal opening lamports across the recorded accounts.
- Open **Tools → Connections → Check a proposed funding link** and enter two successful finalized transaction signatures. A proposed source in a later slot contradicts the link. A source in the same or an earlier slot leaves the link unresolved by this rule.

LangGraph loads the receipts before calling the checked rules in `proofs/Casebook.lean`. The proof applies to the decoded receipt inputs. If Lean is unavailable, the application reports that status and keeps the underlying receipts visible. [Lean rules](proofs/Casebook.lean)

## Rebuild the market replay model

The frozen fills and price observations are sufficient to reproduce the model and briefs offline. The report records both input hashes and the held-out markets or owner groups. The preview selects the most populated held-out cutoff in each family, with the latest timestamp breaking ties. [Captured fills](model/fills.json.gz) · [Captured benchmark prices](model/spot-benchmark.json) · [Run report](model/report.json)

```powershell
.\.venv\Scripts\python.exe scripts/train.py
.\.venv\Scripts\python.exe scripts/workflow.py Prediction
.\.venv\Scripts\python.exe -m unittest discover -s test
```

For another capture, pass a new path to `scripts/collect.py --output`. Use `--resume` with the same path after a public quota resets. Fit that sample with `scripts/train.py --data <capture> --root <output-folder>`. To add the price comparison, run `scripts/benchmark.py --cases <output-folder>/model/cases.json --output <capture-folder>/spot-benchmark.json` and rerun the same training command. The script checks the mint, pool, cutoff and matching price timestamps before attaching the benchmark. Historical feed granularity can leave an interval unavailable.

For Analyst access, set `COINGECKO_PRO_API_KEY` in the invoking process and pass `--pro` to the collectors. The reference capture uses public endpoints. The example environment file lists the required variable name. [.env.example](.env.example)

## Training results

The trained model is a weighted logistic regression. It ranks participants by whether they record material turnover in the next 24 observed fills on the same tape, including the full final timestamp. The label requires at least $25 and at least 25% of the participant's recent observed turnover. Inputs stop at the cutoff. The model distinguishes reported spot senders, derivatives taker subaccounts and prediction position owners.

The capture contains 3,468 public fills in 14 groups. Eleven groups had enough eligible history and follow-up to generate examples. Training used 372 examples and evaluation used 464. Each market family held out entire groups and excluded its held-out participants from training. Prediction groups are sampled owners' histories spanning multiple contracts. Its 16 held-out rows come from two owners. Windows overlap, and a chronological forward test is still outstanding.

| Held-out sample | Rows | Model P@5 | Recency P@5 |
|---|---:|---:|---:|
| All | 464 | 41.0% | 40.4% |
| Spot | 335 | 22.9% | 21.1% |
| Perps | 113 | 47.9% | 49.1% |
| Prediction | 16 | 80.8% | 80.8% |

P@5 averages precision within each cutoff using up to five candidates. Combined average precision was 0.411 for the model and 0.417 for recency. This establishes a comparison point for the product. Production model validation needs later time windows, broader venue coverage, and substantially more prediction samples. Ranking scores are priorities for review. Claims about funding, control, bundle membership, and incident involvement require independent evidence.

## How CoinGecko API is used

Spot collection discovers PumpSwap pools and retrieves their reported fills through GeckoTerminal, with the corresponding CoinGecko Pro endpoints available for an Analyst capture. These fills drive training, address lookup and the two-sided turnover calculation. The spot brief also queries CoinGecko's historical SOL/USD series and GeckoTerminal pool candles to determine whether the token outperformed holding SOL.

The benchmark pairs completed minute-candle closes with SOL/USD observations at the exact same timestamps, one hour apart. The later pair must fall within five minutes of the replay cutoff. Dividing the token's USD price ratio by SOL's USD price ratio gives its return in SOL. The saved observations include retrieval time and source URLs. [CoinGecko historical prices](https://docs.coingecko.com/demo/reference/coins-id-market-chart-range) · [Pool OHLCV](https://docs.coingecko.com/demo/reference/pool-ohlcv-contract-address) · [GeckoTerminal](https://www.geckoterminal.com)

## How Solana is used

This prototype queries bounded address history. The live inspector reads finalized mainnet transactions and decodes native SOL and supported SPL transfers, including inner instructions. It identifies the fee payer and signers from the transaction. The funding trace scans up to six address-history entries per branch, up to 24 per query across one to three hops. Each hop must precede the previous hop's slot. The sample-based address search accepts participants, public transfer endpoints and funding sources. Labeled roles, times and evidence links let the next researcher retrace a result.

## Architecture

| Layer | Source and use |
|---|---|
| Interface | Static HTML, CSS and JavaScript for wallet investigation and market replay. |
| Local API | Python reads finalized Solana activity, assembles evidence and serves the interface. |
| Verification | Lean checks two predicates over receipt data loaded by LangGraph. |
| Perps | Velocity's public data API. Training uses reported taker fills and preserves the subaccount role. |
| Prediction | Jupiter Predict public history. Training uses reported filled orders with their recorded signatures and slots. The brief groups YES and NO fills by contract. |
| AI | Local LangGraph loads the frozen case and trained coefficients, reranks candidates, and checks evidence against the cutoff. |

## Data attribution

On-chain spot data provided by GeckoTerminal. The SOL price benchmark is powered by CoinGecko API. Velocity and Jupiter provide venue-specific execution data. Receipts come from Solana mainnet. [GeckoTerminal](https://www.geckoterminal.com) · [CoinGecko API](https://www.coingecko.com/en/api) · [Velocity](https://docs.velocity.exchange/developers/data-api) · [Jupiter](https://developers.jup.ag/docs/prediction/position-data) · [Solana explorer](https://explorer.solana.com/)
