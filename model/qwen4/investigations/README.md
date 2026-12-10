# Solana investigation training set

The corpus contains 38 successful, finalized mainnet receipts from September 26 and December 10, 2026. It covers five Orca liquidity-position transactions, nine Orca swap transactions, ten Kamino lending transactions with a matched method, and fourteen transactions where the scoped decoder recognized no target program method. The latter still contain real program invocations and parsed transfers.

| | Training | Held-out evaluation |
| --- | ---: | ---: |
| Receipts | 25 | 13 |
| Distinct fee payers | 19 | 10 |
| Questions | 102 | 51 |
| Supported / contradicted / insufficient | 32 / 45 / 25 | 17 / 21 / 13 |
| Orca LP entry / exit | 2 / 1 | 1 / 1 |
| Orca swap | 7 | 2 |
| Kamino with a decoded borrow / other matched lending action | 2 / 5 | 1 / 2 |
| No matched target instruction | 8 | 6 |

There are 29 distinct fee payers and 32 transaction signers. The partitions share zero signatures, fee payers or transaction signers. The selection started with 40 receipts. Two were excluded because their fee payer occurred among the 1,367 actor keys in the original market pilot. None of the 40 signatures occurred among its 3,019 signatures. Shared public infrastructure, vaults, mints and non-signing accounts can still recur.

## Evidence and labels

The 175 parsed SOL or SPL transfer instructions retain source, destination, nominal atomic amount, asset, path and available authority information. Eight transfers use an SPL multisig authority. The corpus preserves that authority and its listed signers. The 37 matched protocol instructions retain raw data, eight-byte discriminator, ABI role bindings and instruction path. Another 95 calls to the target programs retain their raw data and a null decoded method. The method counts and zero-based ABI role indices are in the source manifest. A path such as `4.3` means inner instruction index 3 under top-level instruction 4, with both indices starting at zero. Stack height, where present, supplies additional execution context. [Solana RPC data structures](https://solana.com/docs/rpc/json-structures) · [Orca generated client](https://github.com/orca-so/whirlpools/tree/044d08286c12eff1948b78f8cb692bb9e05ebdcd/ts-sdk/client/src/generated/instructions/) · [Kamino IDL](https://github.com/Kamino-Finance/klend-sdk/blob/6a26d6f1b5afb29953ffd139ee8c0c4ca5f26ce6/src/idl/klend.json)

The eight question families cover signed nominal transfer arithmetic, exact program/discriminator matches, ABI-role comparison with the fee payer, Orca position openings or closures paired with liquidity changes, Kamino debt-side versus collateral-side instruction counts, unresolved method tags, common-control claims and claims about trading intent. For example, a completed swap can have zero occurrences of a particular liquidity-increase discriminator. Unmatched tags leave the meaning of those invocations open. A fee-payer role or receipt-level movement supplies no evidence about a person's motive or beneficial ownership.

Each question uses one receipt. Fourteen receipts supply three questions apiece, nine supply four, and fifteen supply five. The three verdicts measure what the supplied evidence establishes. Nominal transfer sums omit changes from fees and other instruction types. Operation counts do not measure debt, collateral balances or position value. The convenience sample uses a limited decoder registry and concentrates on two dates. The 153 generated questions do not represent 153 independent transactions or a model-training outcome.

## Files and reproduction

- `corpus.json` contains normalized receipts, exact mainnet explorer URLs, canonical SHA-256 digests of the original JSON RPC results, and selection exclusions.
- `train.jsonl` contains system, user and assistant chat messages. `questions.jsonl` contains only question IDs and system/user messages. `answer-key.jsonl` contains the held-out verdict, card citations, numeric answer or null, and explanation.
- `manifest.json` maps every question to its receipt and split, records training IDs in file order, supplies source and decoder identities, and gives hashes of the four data artifacts. Card labels E1 and E2 can change order by question. Public key aliases refer only to one receipt.

From the project root, rebuild the five generated files from the frozen corpus with `python scripts/prepare_investigations.py`. Use `--output PATH` for a separate copy. To compare every frozen normalized receipt and canonical result digest with a fresh finalized mainnet response, add `--verify-rpc`. The original raw JSON caches can also be imported with `--import-receipts FILE [FILE ...]`. The importer checks finality, signature/slot agreement, pilot overlap and conflicting duplicate signatures. [Solana getTransaction](https://solana.com/docs/rpc/http/gettransaction) · [Solana getSignatureStatuses](https://solana.com/docs/rpc/http/getsignaturestatuses)

The publication check compared all 38 retained receipts with live RPC, matched the 12 observed method discriminators against pinned official client sources, checked transfer amounts and ABI bindings against the captured originals, and reproduced the generated files byte-for-byte offline. The existing scorer accepted the complete formatted answer-key fixture and rejected a deliberately incorrect citation.
