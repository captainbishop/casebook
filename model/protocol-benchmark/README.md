# Protocol investigation benchmark

Five cases replay five real finalized Solana transactions using published references for SPL Stake Pool and Privacy Cash. Both program addresses and all five signatures were checked against the 153 training examples and are absent. The benchmark compares the same loaded Qwen4 checkpoint with its LoRA adapter disabled and enabled.

| Exercise | What a passing answer establishes |
| --- | --- |
| Stake Pool deposit | Finds the receipt from a wallet and bounded slot range. Distinguishes the initial funding transfer from the transfer into the reserve and identifies the shares actually minted. |
| Stake Pool withdrawal | Finds the reserve payout, separates burned shares from fee shares, and reconciles the gross SOL payout with the recipient's balance change. |
| Stake Pool reversed chronology | Checks both finalized slots and rejects the proposed deposit-to-withdrawal link. The withdrawal came first. |
| Privacy Cash balance changes | Reconstructs 2.363723130 SOL debited from the pool and 2.349450100 SOL credited to the recipient. Accounts separately for the protocol fee, network fee and lamports used to create accounts. |
| Privacy Cash proposed exits | Verifies the 7.9 SOL deposit and checks both proposed exits. The earlier candidate is contradicted by slot order. The later candidate's funding link remains unresolved. |

Each run starts with the seed and question. Qwen4 can read the protocol reference, scoped wallet history, transaction status or receipt. Both runs receive identical frozen public observations. The grader checks exact units, instruction paths, the required evidence reads, and the distinction between contradicted and unresolved claims. The JSON report retains every model reply and tool choice. This replay covers the named transactions and observed records. Broader exit discovery, model accuracy on other protocols and live tool integration still need evaluation.

The Stake Pool receipt slots followed the last recorded upgrade. The publicly released v2.2.0 binary matched deployed ProgramData byte for byte. The Privacy Cash interpretation uses a pinned published source and finalized transaction observations corroborated by two RPC providers. [SPL instruction layouts](https://github.com/solana-program/stake-pool/blob/600c4a92286a7ec06404cc03172c10269068396a/program/src/instruction.rs) · [SPL release](https://github.com/solana-program/stake-pool/releases/tag/program%40v2.2.0) · [Privacy Cash program](https://github.com/Privacy-Cash/privacy-cash/blob/f79b82ffccdbdc086da80dc18a3d99f43b5aa52c/anchor/programs/zkcash/src/lib.rs) · [Privacy Cash public circuit inputs](https://github.com/Privacy-Cash/privacy-cash/blob/f79b82ffccdbdc086da80dc18a3d99f43b5aa52c/circuits/transaction2.circom#L8)

## Run with a saved adapter

The evidence, tool loop and grader passed local tests with scripted responses. The base-versus-adapter GPU result is pending verification.

Save an adapter with the Qwen4 training workflow, then run the comparison from the repository root. The report records the model's evidence reads, findings and grade for each question. [Training setup](../qwen4/README.md)

The repository runner gives both models anadu's proof tools. Each case allows five reads and up to two Lean checks. Transfer totals, balance changes, and paths are grounded in receipts read during the case. The model receives the verdict before answering, and the trace records the theorem and cited evidence. Case grades use the same answer key and required reads. Install the app dependencies and pinned Lean to run the proof checks. [App dependencies and Lean setup](../../README.md#verify-evidence-with-lean)

```sh
python scripts/train_qwen4.py evaluate --adapter ../casebook-fit/adapter --output ../casebook-eval --protocol
```

Use `--privacy-only` to recheck the two Privacy Cash cases with both models. With `--recover-tool-reads`, the evaluator can accept one complete read request at the end of a prose reply when it names a record in the benchmark evidence. Each recovered read is marked in the report.

```sh
python scripts/train_qwen4.py evaluate --adapter ../casebook-fit/adapter --output ../casebook-privacy-recheck --privacy-only --recover-tool-reads
```

Use `--tool-only` for the five protocol cases and one guided Lean replay. Both models get one retry for an invalid reply or an answer submitted before reading a transaction. The five cases use the original answer key. The guided replay also requires a Lean verification of the cited recipient's balance change. The report records evidence coverage, proof verdicts and correct answers.

```sh
python scripts/train_qwen4.py evaluate --adapter ../casebook-fit/adapter --output ../casebook-tool-eval --tool-only
```

Add `--grounded-reads` to check address and signature types before charging a read. A receipt supplies the slot for later status requests, and repeated reads reuse earlier observations. The five-read limit still applies to new lookups. A separate turn limit bounds retries. Stake Pool receipts also identify decoded roles at the exact instruction path and cite the published layout behind each role.

For a decoded protocol action, the runner checks the answer against the referenced program and finalized receipt. It gives the model one chance to read the source and correct a mismatched action path or account role. The model generates the revised answer. Long conversations use the remaining context for generation, up to the configured reply limit.

## Multi-turn training

The training curriculum uses simulated protocol layouts and amounts. Demonstrations contain the assistant's tool requests, the returned observations, Lean verdicts where applicable, and a grounded final answer. Cases vary the instruction layout, evidence order, and amount types. Some ask the model to resolve a contradicted calculation, follow a visible transfer path, or leave an unsupported link unresolved.

Training, practice, and transfer programs have distinct addresses and receipts. Practice transcripts qualify for further training when they pass the grader with the required evidence and proof. The five public replays remain evaluation cases. The transfer suite adds three simulated privacy cases and four simulated cases across liquidity, perps, prediction, and lending. Reports show the public and simulated privacy scores independently.

Install the app dependencies and pinned Lean toolchain, then build the verified demonstrations outside the checkout.

```sh
python scripts/train_qwen4.py prepare-tool-data --output ../anadu-learning-data
```

## Corrective training

The refined adapter first runs the original public cases with the updated read tools. It then tries practice cases using Associated Token Account and Raydium CPMM receipts. A correction replays the observed tool responses and verifies the continuation against the receipt and published instruction layout. Earlier assistant turns stay in the dialogue with their loss masked. Verified continuations and a sample of earlier training dialogues provide the supervised targets.

The comparison uses the same prompts, tools and budgets before and after training. The five original public cases measure regression, and new cases on Address Lookup Table and Meteora DLMM measure transfer to protocols outside the correction set. The report includes full case passes, evidence coverage, account roles, instruction paths and Lean verdicts.

In the corrective round, the refined adapter passed all 12 public practice cases. The weight update used three failed attempts from the earlier simulated practice split. Each corrected continuation passed its evidence checks, including the required Lean verdict where applicable.
