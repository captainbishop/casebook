# Case replay exercises

This extension contains 13 labeled training examples across four source groups and 10 evaluation questions across three investigation groups. CoinDCX and BitoPro supply public investigation cases. An ordinary CCTP transfer and an Orca two-hop swap supply controls. SwissBorg, the Bybit/eXch records and the Genesis creditor case stay on the evaluation side. Each question links to dated reports or public transaction receipts in [the case source index](source-index.jsonl). The [SwissBorg withdrawal proof](swissborg-withdrawals.json) records all eight receipts with times, paths and exact lamports.

The replays train pattern recognition across incidents and ordinary transactions. Examples teach the model how a bridge handoff ties together two receipts, how an internal swap leg can resemble a separate transfer, and how a reported estimate, seizure, and restitution call for different evidence. The controls give the model ordinary activity to compare with incident claims. Held-out case groups test whether it can apply these patterns to new records when evidence is supplied. The sample is small. A seed-only investigation also tests whether the model can choose the reads needed to find that evidence. [Protocol investigation benchmark](../../protocol-benchmark/README.md)

From the project root, run `python scripts/prepare_case_replays.py` to regenerate the JSONL files. The existing scorer accepts model completions in `{"id":"…","raw":"…"}` format.

```console
python scripts/qwen4.py score responses.jsonl --answer-key model/qwen4/case-replays/answer-key.jsonl
```

The extended Qwen4 run combines the market pilot, receipt investigation examples and case replays. Its 153 training examples and 77 held-out questions are verified against the run fingerprints. [Training workflow and results](../README.md) · [Live read-tool benchmark](../../seed-benchmark/README.md)
