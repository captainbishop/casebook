# Casebook product design

Casebook is a Solana research terminal for traders, analysts, protocol teams, and investigators. Its common starting point is a public address, mint, program, transaction, or market. Every question can be saved with its time window and sources so the next analyst can reproduce the work.

## Interface

The investigation workspace displays a subject, its observed activity and the selected receipt. The market workspace uses the same source-linked evidence to explain trading activity through a historical cutoff. The broader interface design covers the following workflows.

| Screen | What an analyst can do |
|---|---|
| Explore | Open a public wallet, mint, program, market, or signature. Pivot to trades, holdings, liabilities, program roles, associated token accounts, and counterparties. Open any result at a historical cutoff. |
| Markets | Inspect fills, open positions, liquidity, valuations, and protocol-specific events. Put spot, perp, prediction, and lending timelines on the same clock. |
| Connections | Expand from any public key by inbound SOL, token transfer, signed role, authority, or shared venue. Set direction, dates, value, hops, programs, and supported account types. Keep every edge tied to a receipt or sourced label. |
| Query and replay | Build an editable query from filters or a plain-language question. Freeze the cohort as of a selected event, compare its later behavior with a control group, and rerun the same query on a different seed. |
| Cases and monitoring | Review findings, hypotheses, unresolved paths, and scope. Export query criteria and receipt pointers. Turn a dated query into a monitor for new public activity. |

The working terminal opens three market replays, runs a trained activity model through LangGraph, and exports briefs with source fills. An exact-address lookup searches all captured fills through the selected cutoff. A researcher can pivot from a receipt signer, transfer account, or funding source into that lookup. The spot replay also compares a token's return with holding SOL over the same hour. The wallet view paginates finalized address mentions and polls while a watch is active. Positions show current Kamino snapshots. Indexed historical search, historical position reconstruction, reviewed entity labels, and persistent monitors are planned work.

## What to evaluate in each market

| Market | Questions the terminal should support | Evidence the adapter needs |
|---|---|---|
| Launchpads and degen | Who authorized the launch or received early allocations? Which fresh participants received SOL before they traded? Did the same funding or authority recur across other launches? Did a group accumulate before a spike and sell during it? Did execution cluster in the same slot, and is there a verifiable bundle record? | Mint, metadata and authority instructions, buyer fills, transaction execution position, native SOL paths, pool creation and liquidity movements. |
| Spot trading | Did a move coincide with concentrated buying, a liquidity change, or a repricing across venues? Did the same wallets rotate into another asset? How much did their trades realize? | Timestamped CoinGecko price and trading history, fill direction and realized proceeds, overlapping-pool coverage, and contemporaneous baseline. |
| Perps | Was a move accompanied by new risk, positions closing, margin additions, or liquidations? Which funding and fees account for wallet returns? What overlaps with a wallet's spot, lending or event exposure? | Subaccount-to-authority history, order vs executed fill, position changes, collateral, oracle, funding, settlement, and program-specific liquidation records. |
| Prediction | Did an odds jump involve executable depth and many filled participants? Which groups entered early, changed sides, hedged elsewhere, or claimed the payout? | Event and position IDs, quote/depth snapshots, YES/NO fills, position ownership, resolution terms, settlements, and payout receipts when available. |
| LP and yield | Where did liquidity go after a withdrawal? Can an alternative venue absorb the same trade? Which costs and incentives explain LP returns? | Share ownership, deposits and withdrawals, fees, pool curve and state, and comparable route quotes at the scored size. |
| Lending and staking | Which accounts cross a health threshold under the same market shock? How much usable liquidity is locked in staking or lenders, and where does collateral depend on the same asset? | Obligations and liabilities, oracle snapshots, protocol risk parameters, LST exchange rates, and redemption records. |
| Stablecoins, bridges, and payments | Where did a new stablecoin inflow go? Which balances became collateral, trading inventory, payments, or assets bridged out? | Native/token transfers, mint and burn records, bridge receipts or protocol messages, known venue classifications, and position credits. |
| RWAs and treasuries | How did a vote or treasury action change exposure? What price and liquidity were available around the change? | Mint and redemption terms, underlying reference market schedule, authenticated governance actions, onchain treasury holders, and market observations. |
| NFTs and consumer programs | Which wallets enter, return, or become paying users after a launch or incentive round? Which other programs do they engage with? | Owner changes, purchases, program actions, explicit retention windows, deduplicated address roles, and comparable wallet cohorts. |
| Incident investigations | Which prior reviewed case shares a verified signer, instruction authority, or visible funding path? Where is the last confirmed movement of assets? | Finalized receipt and exact instruction path, source attributions, case history, observed asset transitions, and public visibility boundaries. |

## Investigations that span markets

- **Did the wallets that bought a launch also finance its exit?** Start from a specific liquidity withdrawal, freeze the buyer list immediately before it, and follow actual transfers of proceeds. Compare with fee sponsors, routers and ordinary market makers that also appear on both sides. A shared service can explain the overlap. A verified transfer can establish a funding relationship. An instruction signed under the same authority supports a separate claim about control.
- **Did a stablecoin inflow add buying power or repay debt?** Start from a bridge redemption, follow the credited token accounts, and join their owners to dated lending obligations, spot swaps and perp collateral deposits. A repayment and a new margin deposit can look identical in a transfer-only dashboard. The relevant evidence is which obligation or subaccount changed and by how much.
- **Was a prediction position an isolated bet or part of a hedge?** Anchor on a contract's published resolution condition, then reconstruct the participant's fills and signed authority on any related perp account. Compare the two exposure changes at the same time and identify any missing venue history. Opposing exposures support a hedge hypothesis. The participant's intent remains unresolved.

The current replays handle smaller questions that the capture can answer directly. The spot brief measures the gap between turnover and net buying. The perp brief repeats the flow calculation after removing the largest taker. The prediction brief measures owner concentration on one contract in the sampled histories. Each lets a reader inspect the underlying fills or take the Markdown brief elsewhere.

## How a finding earns its label

A wallet can be a fee payer, transaction signer, program authority, token-account owner, or venue subaccount. The displayed role comes from the specific instruction or source field. Native SOL funding is joined by actual transfer destination and source. A sponsor can pay fees for an otherwise unfunded signer. A later funding link stays outside an earlier replay cutoff.

Same-slot fills, tight execution order, and common funders are review leads with identifiable records. A confirmed bundle requires a source that lists the bundle members, such as a Jito status lookup with a known bundle ID. A prior incident link includes its reviewed public source and the exact address role. An onchain role supports a wallet-level finding. Real-world attribution requires independently verified evidence. For privacy protocols, the graph records the public events and treats shielded links as unresolved.

| Record | Minimum information |
|---|---|
| Onchain event | Slot, timestamp, transaction signature and instruction path, program, asset and amount, participants and roles, decoder version. |
| Venue event | Venue, instrument, order or fill identifier, recorded timestamp, units, source endpoint and receipt if available. |
| Market observation | Source, pool or instrument, observed metric, event time, retrieval time, and quote currency. |
| Case finding | Exact query and time range, supporting records, alternatives considered, coverage, and review status. |

Use an indexed Solana provider for on-demand historical reach, a receipt store for reproducibility, and protocol adapters for precise semantics. The coverage page identifies which programs have raw transactions, decoded actions, fills, historical positions, or only a snapshot. CoinGecko drives market selection, price and liquidity evidence, and comparable historical valuation. Native SOL funding and authoritative instructions come from Solana. Perps, prediction, and collateral need venue-aware interpretation.

## Model development and validation

LangGraph orchestrates the investigation. A planned workflow resolves the seed, anchors the date, selects read-only queries, ranks leads, tests rival explanations, and prepares an analyst-reviewed case. In the local app it runs the trained logistic ranker and attaches the archived evidence. Market briefs calculate their findings directly from the source records. Their descriptive statistics and price comparisons can be checked independently of the model.

The first target is observable follow-up turnover, which is available across spot, perps, and prediction. It provides a reproducible baseline for ordering the review queue. The next training targets should reflect market-specific questions, such as meaningful signed-authority recurrence, early-accumulation exits, changes in derivatives exposure, or the concentration of filled prediction volume. Train with time-correct features, held-out events and actors, and explicit controls such as fee-payer-only overlap or ordinary liquidity migration. Test the later targets against recorded evidence before they affect the queue.

[Jito bundle status documentation](https://docs.jito.wtf/lowlatencytxnsend/#getbundlestatuses) · [CoinGecko historical trades](https://docs.coingecko.com/reference/pool-trades-contract-address-range) · [Velocity data API](https://docs.velocity.exchange/developers/data-api) · [Jupiter prediction history](https://developers.jup.ag/docs/prediction/position-data) · [LangGraph](https://docs.langchain.com/oss/python/langgraph/overview)
