# Seed benchmark

The first live run passed five of five checks against finalized Solana data. Casebook's read tools started with one address and a slot interval or a transaction signature. The runner used a fixed retrieval procedure, saved its tool calls and graded the returned data against frozen expected evidence. Qwen4 did not participate in this run. [Results and tool trace](result.json) · [Seeds](seeds.json) · [Expected evidence](expected.json)

| Check | Observed result |
| --- | --- |
| Stake history | Discovered eight distinct withdrawals from the address history and crossed the requested starting slot. The withdrawals total 192,623.410088043 SOL. |
| Orca position exit | Found the liquidity decrease, fee collection and position close at their exact instruction paths. Matched one token movement's raw quantity, mint, token accounts and owners. |
| Kamino lending action | Matched the borrow instruction and its path. |
| Unsupported method | Observed the Kamino program in the receipt and left its action unresolved under the current decoder. |
| Failed receipt | Reported the failed transaction with zero settled transfer instructions. A failed transaction can still charge its fee. |

From the project directory, run `python scripts/seed_benchmark.py --output ../casebook-seed-results.json` to repeat the check against Solana mainnet. This is a public development suite. The slot interval bounds the address-history check, and the runner records when it reaches that bound. Provider errors remain visible in the trace. The run retried one HTTP 429 and then completed that check.

Further retrieval evaluation needs independently labeled multihop paths and bridge handoffs, historical position state, and checks for missed or duplicate live events.
