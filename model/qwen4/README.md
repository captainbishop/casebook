# anadu training and evaluation

anadu uses a LoRA adapter fine-tuned on a pinned Qwen4-35B-A3B checkpoint. The extended dataset combines 38 market exercises from captured spot, perp, and prediction fills, 102 Orca, Kamino and transfer exercises, and 13 public case replays. Its 77 held-out questions test verdicts, exact quantities and which evidence supports an answer. [Investigation corpus](investigations/README.md) · [Case replays](case-replays/README.md) · [Training record](training-runs.json)

## Hardware and configuration

The market pilot and original extended run each used **one NVIDIA Tesla T4 with 16 GB GDDR6 VRAM**. They used the packed UD-IQ2_XXS checkpoint, a 2,048-token context, rank-16 LoRA, batch size one, four gradient accumulation steps, and one epoch of supervised fine-tuning. Allow approximately 23 GB for the checkpoint download and additional disk space for the runtime and adapter. [NVIDIA T4 specifications](https://www.nvidia.com/en-us/data-center/tesla-t4/) · [Pinned checkpoint](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/tree/3260a77d6f04ad2a5b227b1915b6a1d148140fad)

The multi-turn supervised round used **one NVIDIA L40S with 48 GB GDDR6 ECC VRAM** and compute capability 8.9. It continued training from the extended adapter with rank-16 LoRA and a 3,072-token context. One epoch over 48 verified tool-use demonstrations and 39 rehearsal examples took 22 optimizer steps. The training batch size was one with four gradient accumulation steps. [NVIDIA L40S specifications](https://www.nvidia.com/en-us/data-center/l40s/) · [Tool-use curriculum](../protocol-benchmark/README.md#multi-turn-training)

The refinement round used the same hardware and context for seven optimizer steps. It combined the three practice investigations that met the evidence, proof, and answer checks with 25 examples from the supervised round.

The corrective round used **one NVIDIA L40S with 48 GB GDDR6 ECC VRAM** and compute capability 8.9. It continued from the refined adapter with rank-16 LoRA and a 3,072-token context. One epoch over three verified corrections and three rehearsal dialogues took two optimizer steps, with batch size one and four gradient accumulation steps. [NVIDIA L40S specifications](https://www.nvidia.com/en-us/data-center/l40s/)

The live-agent round continued from the corrective adapter (`58ba2c9f9d3e...`) on one NVIDIA L40S with a 4,096-token training window (8,192-token evaluation context). One epoch over 48 Lean-verified live-tool demonstrations (covering `trace`, `program`, `source`, `account`, `bridge`, `portfolio`, `archive`, `launch`, and `attribution`) plus 16 protocol-benchmark rehearsal dialogues took 16 optimizer steps (trained SHA-256 `f84f94e40be39ae74e879b481394cf4324d96efaefe635eb0d5ad6f649f7e780`).

The Round 7 protocol-mastery update continued from the live-agent adapter (`f84f94e40be3...`) on one NVIDIA L40S for 11 optimizer steps (`lr=5e-5`, 4,096-token training window) over 44 targeted dialogues covering multi-page decoy CPI pagination, live Anchor PDA state decoding (`account`), Token-2022 extensions, and program upgrade diffs (trained SHA-256 `6d9fd8bf9f183400ba48105a35246e85960bb703ffcf015b7994a611f14361db`).

The Round 8 autonomous investigator update continued from the Round 7 adapter (`6d9fd8bf9f18...`) on one NVIDIA L40S for 21 optimizer steps (`lr=4e-5`, 6,144-token training window, 523.5 s) over 81 Lean-verified dialogues covering multi-chain EVM/BTC/Tron tracking & address-poisoning detection, cross-chain bridge aggregation (Relay, Mayan, CCTP, Socket, deBridge), cost-basis PnL, forensic SQL, native `.sol` SNS / Discord Snowflake / Wayback provenance, read-only delegate inspection, and 6-tool open-ended autonomous investigations (trained SHA-256 `4e0fe3d0f993ae8e31b5f1d1312014a3919a2d2e00c7520c4745348f3aa555f9`). All training keys were verified disjoint from every live mainnet benchmark case.

Candidate follow-on rounds (Round 9 and Round 10) evaluated expanded curricula up to 30 families / 180 Lean-verified dialogues covering Pump.fun slot-0 bundling, protocol-mechanics tracing, multi-format intake, and law-enforcement freeze dossiers on one NVIDIA L40S (`lr=3.5e-5`, 6,144-token window). Round 10 (`981f675d...`) passed 11/11 evaluated live mainnet study cases before early termination, but regressed on 2/3 early public protocol regressions (`stake-pool-exit` and `stake-pool-reversed-chronology`). Under Casebook's strict zero-regression promotion gate, Round 10 was not promoted; **Round 8 (`4e0fe3d0...`)** remains the active production adapter paired with the upgraded 29-tool generalist runtime and per-turn Lean 4 verification loop.

Use a CUDA-enabled Linux Python environment with PyTorch `2.14.1+cu130` and a compatible NVIDIA driver. Install the packages used by the training recipe.

```sh
python -m pip install sentencepiece protobuf 'datasets>=4.7.0,<5' 'huggingface_hub>=0.34.0' hf_transfer
python -m pip install --no-deps 'unsloth==2026.12.4' 'unsloth_zoo==2026.12.3' bitsandbytes accelerate 'peft==0.22.0' 'trl==1.15.0' triton
unsloth install-kernels
python -m pip install --no-deps --upgrade 'torchao>=0.16.0'
python -m pip install 'transformers==5.18.0' 'gguf>=0.17.0'
```

## Reproduce the run

From the Casebook root, verify the dataset fingerprints and choose output directories beside the checkout. The fingerprint command needs only Python.

```sh
python scripts/train_qwen4.py verify-data
python scripts/train_qwen4.py fit --output ../casebook-fit
python scripts/train_qwen4.py evaluate --adapter ../casebook-fit/adapter --output ../casebook-eval --protocol
```

The fit saves the adapter and verifies the saved tensor fingerprint. Evaluation starts from the saved checkpoint and writes answers as it goes. Rerun the same command to continue from the last complete answer. Omit `--protocol` to run the evidence cards alone. Put `--pilot` before `verify-data`, `fit` or `evaluate` to select the original market-only dataset. [Protocol benchmark](../protocol-benchmark/README.md)

For the proof-backed protocol exercises, also install the root `requirements.txt` and set up the pinned Lean toolchain. The checker uses receipts the model reads during the exercise and returns its verdict before the model answers. [Lean setup](../../README.md#verify-evidence-with-lean)

## Recorded results

| Run | Training examples | Held-out / live cases | Optimizer steps | Base matched all checks | Adapter matched all checks |
| --- | ---: | ---: | ---: | ---: | ---: |
| Market pilot | 38 | 16 | 10 | 11/16 | 12/16 |
| Extended (evidence cards) | 153 | 77 | 39 | 23/77 | 53/77 |
| Live-agent (6-case mainnet study) | 64 | 6 | 16 | 4/6 | 5/6 |
| Round 7 (8-case mainnet study) | 44 | 8 | 11 | 6/8 | 7/8 |
| Round 8 (14-case blind mainnet + Hylo study · **Active**) | 81 | 14 | 21 | 3/6 (new 6) | 14/14 |
| Round 10 (30-family curriculum · **Held at gate**) | 180 | 11 eval'd | 45 | - | 11/11 live · regressed 2/3 protocol |

On the 77 held-out evidence cards, the extended adapter matched 53/77 in bare JSON (37/51 investigation, 12/16 market, 4/10 case replay) versus 23/77 for the base checkpoint (0 bare JSON). On the expanded 14-case blind live mainnet benchmark (`scripts/live_study_benchmark.py`), the Round 8 adapter (`4e0fe3d0...`) passed 14/14 (100%) grounded cases in 21 total tool reads and 35 turns, covering all 8 original Solana cases (including `nested-swap`), all 5 blind Hylo exploit cases (exploit program and authority, Mayan Swift cross-chain fill, Relay `deposit_native` decoding, Ethereum breakout tx, and Squads white-hat bounty memo), and direct on-chain `.sol` PDA, Discord Snowflake, and Wayback provenance (versus Base 3/6 in 33 turns on the 6 new blind cases). On the five public protocol regressions at 4,096 context, Round 8 improved to 4/5 (recovering both `stake-pool-withdrawal` and `privacy-cash-balance-changes`).

## Low-latency CUDA serving (`llama.cpp`)

For interactive streaming inside Casebook, the verified Round 8 safetensors adapter (`4e0fe3d0...`) runs on one NVIDIA L4 (24 GB VRAM) or NVIDIA L40S (48 GB VRAM) GPU via CUDA `llama-server` (`llama.cpp`) against the pinned `UD-IQ2_XXS` GGUF checkpoint.

Because the `qwen4exp` GGUF merges `linear_attn.in_proj_qkv` (`8192 x 2048`) and `linear_attn.in_proj_z` (`4096 x 2048`) into `blk.{bid}.attn_qkv_gate.weight` (`12288 x 2048`), the converter fuses that pair of rank-16 LoRAs into an exact block-diagonal rank-32 LoRA (scaling `B_fused` by `2.0` to keep `alpha / rank = 1.0` exact) and maps `ssm_out` and attention projections 1-to-1 with shape verification. On one NVIDIA L4 (24 GB) with a 16,384-token context, FlashAttention, and `--reasoning-format deepseek --reasoning-budget 280`, warm requests return the first token in ~1.5s and stream at ~47 to 48 tokens/sec.

The pilot scores were recomputed from the saved replies using the same scorer for both models. An answer passes when its verdict, requested number or null, and citation set all match the key. The extended run's saved adapter has 14,254,080 parameters and a verified tensor fingerprint. The evidence-card scores measure reasoning over supplied records. The protocol benchmark separately checks evidence selection and reconstruction from a seed.

The market pilot and original extended GPU runs preceded this repository. The standalone commands use their pinned inputs and fine-tuning settings. Their dataset fingerprint checks were verified locally.

## Market replay data

The capture contains 3,468 public fills across 14 source groups. From the repository root, run `python scripts/qwen4.py prepare --output ../casebook-market-exercises` to recreate the 38 market training examples and 16 held-out questions. The script reads the frozen fills and the replay report's held-out group IDs. It excludes held-out fill IDs and transaction signatures from the training examples. [Frozen fills](../fills.json.gz) · [Replay report](../report.json) · [Market training examples](train.jsonl) · [Held-out market questions](questions.jsonl)

### Reproduce the local replay

The same fills power the local replay, and the frozen price observations supply its token-versus-SOL comparison. The replay report records both input hashes and the held-out market or owner groups. The preview chooses the held-out cutoff with the most candidates in each market, using the latest timestamp to break ties. [Captured benchmark prices](../spot-benchmark.json)

From the repository root with the app dependencies installed, run the following commands to regenerate the replay data, review the prediction case, and run the tests. [Local setup](../../README.md#run-locally)

```console
python scripts/train.py
python scripts/workflow.py Prediction
python -m unittest discover -s test
```

To produce replay data from a new capture, pass a path to `scripts/collect.py --output` and use `--resume` with that path after a public quota resets. Run `scripts/train.py --data <capture> --root <output-folder>`. For the price comparison, run `scripts/benchmark.py --cases <output-folder>/model/cases.json --output <capture-folder>/spot-benchmark.json` and repeat the rebuild. The script checks the mint, pool, cutoff and matching price timestamps before attaching the benchmark. Historical feed granularity can leave an interval unavailable.

### Replay ranking baseline

The replay's ranking uses weighted logistic regression to prioritize participants who are likely to record material turnover in the next 24 observed fills, including additional fills at the final timestamp. The target requires at least $25 and at least 25% of the participant's recent observed turnover. Inputs stop at the cutoff. Participants are reported spot senders, derivatives taker subaccounts, or sampled prediction position owners.

Eleven captured groups had enough history and follow-up to yield ranking rows. The replay baseline fit 372 rows and evaluated 464. Each market family held out entire groups and excluded their participants from fitting. Prediction groups sample owners' histories across multiple contracts. The 16 held-out prediction rows represent two owners. Windows overlap, and a chronological forward test is still outstanding.

| Held-out sample | Rows | Ranking P@5 | Recency P@5 |
|---|---:|---:|---:|
| All | 464 | 41.0% | 40.4% |
| Spot | 335 | 22.9% | 21.1% |
| Perps | 113 | 47.9% | 49.1% |
| Prediction | 16 | 80.8% | 80.8% |

P@5 averages precision within each cutoff using up to five candidates. Combined average precision was 0.411 for the replay ranking and 0.417 for recency. Production validation needs later time windows, broader venue coverage, and more prediction samples. Claims about funding, control, bundle membership, and incident involvement require independent evidence.
