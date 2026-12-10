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
