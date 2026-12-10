"""Fine-tune Qwen4 or evaluate a saved Casebook adapter."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import runpy

from qwen4 import DEST, ROOT, score


BASE = "unsloth/Qwen4-35B-A3B-GGUF"
REVISION = "3260a77d6f04ad2a5b227b1915b6a1d148140fad"
GGUF = "UD-IQ2_XXS/Qwen4-35B-A3B-UD-IQ2_XXS-00001-of-00002.gguf"
CONTEXT = 2048
SEED = 3407
SUITES = (("market", DEST), ("investigation", DEST / "investigations"), ("case_replay", DEST / "case-replays"))
PACKAGES = ("unsloth", "unsloth_zoo", "transformers", "trl", "peft", "torch")


def read_rows(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def save_text(path, text):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def save_json(path, data):
    save_text(path, json.dumps(data, indent=2) + "\n")


def fingerprint(value):
    return sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def load_dataset(pilot):
    training, questions, answer_key = [], [], []
    counts, question_suites = {}, {}
    for suite, folder in SUITES[:1] if pilot else SUITES:
        examples = read_rows(folder / "train.jsonl")
        held_out = read_rows(folder / "questions.jsonl")
        key = read_rows(folder / "answer-key.jsonl")
        ids = [row["id"] for row in held_out]
        if ids != [row["id"] for row in key] or len(ids) != len(set(ids)) or set(ids) & question_suites.keys():
            raise ValueError(f"Evaluation IDs are inconsistent in {suite}.")
        if any([message["role"] for message in row["messages"]] != ["system", "user"] for row in held_out):
            raise ValueError(f"Unexpected message roles in {suite} evaluation.")
        counts[suite] = len(examples)
        training.extend(examples)
        questions.extend({"id": row["id"], "messages": row["messages"]} for row in held_out)
        answer_key.extend({"id": row["id"], "expected": row} for row in key)
        question_suites.update(dict.fromkeys(ids, suite))
    manifest = {
        "base": BASE, "base_revision": REVISION, "gguf_file": GGUF, "seed": SEED,
        "train_rows": len(training), "held_out_questions": len(questions), "training_counts": counts,
        "training_data_sha256": fingerprint(training), "evaluation_prompts_sha256": fingerprint(questions),
    }
    return training, questions, answer_key, question_suites, manifest


def gpu_model():
    from unsloth import FastLanguageModel
    import torch

    if not torch.cuda.is_available():
        raise RuntimeError("This training workflow requires a CUDA GPU.")
    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name=BASE, revision=REVISION, gguf_file=GGUF,
        gguf_packed=True, offload_layers="auto", max_seq_length=CONTEXT,
    )
    return model, tokenizer


def attach_adapter(model):
    from unsloth import FastLanguageModel

    return FastLanguageModel.get_peft_model(
        model, r=16, lora_alpha=16, lora_dropout=0, bias="none", random_state=SEED,
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "in_proj_qkv", "in_proj_z", "out_proj"],
        use_gradient_checkpointing="unsloth",
    )


def adapter_slots(model):
    return {name.replace(".default.", "."): parameter for name, parameter in model.named_parameters()
            if ".lora_A.default." in name or ".lora_B.default." in name}


def adapter_digest(tensors):
    import torch

    if not tensors:
        raise ValueError("No Casebook LoRA tensors were found.")
    digest = sha256()
    for name, tensor in sorted(tensors.items()):
        digest.update(name.removesuffix(".weight").encode() + b".adapter.weight")
        digest.update(tensor.detach().cpu().contiguous().view(torch.uint8).numpy().tobytes())
    return digest.hexdigest()


def fit(model, tokenizer, examples, output, manifest):
    from datasets import Dataset
    from importlib.metadata import version
    import torch
    from trl import SFTConfig, SFTTrainer
    from unsloth import FastLanguageModel
    from unsloth.chat_templates import train_on_responses_only

    model = attach_adapter(model)
    initial = adapter_digest(adapter_slots(model))
    FastLanguageModel.for_training(model)
    dataset = Dataset.from_list([{"text": tokenizer.apply_chat_template(
        row["messages"], tokenize=False, add_generation_prompt=False,
        enable_thinking=False, reasoning_effort="off",
    )} for row in examples])
    trainer = SFTTrainer(
        model=model, tokenizer=tokenizer, train_dataset=dataset,
        args=SFTConfig(
            output_dir=str(output / "training"), dataset_text_field="text", max_length=CONTEXT,
            per_device_train_batch_size=1, gradient_accumulation_steps=4, num_train_epochs=1,
            warmup_steps=1, learning_rate=2e-4, optim="adamw_8bit", weight_decay=0.001,
            lr_scheduler_type="linear", logging_steps=1, save_strategy="no", seed=SEED,
            push_to_hub=False, report_to="none",
        ),
    )
    trainer = train_on_responses_only(trainer, instruction_part="<|im_start|>user\n",
                                     response_part="<|im_start|>assistant\n")
    if any(all(label == -100 for label in row["labels"]) for row in trainer.train_dataset):
        raise RuntimeError("At least one example has no assistant tokens for training.")
    result = trainer.train()
    tensors = adapter_slots(model)
    trained = adapter_digest(tensors)
    if initial == trained:
        raise RuntimeError("The training run left the adapter weights unchanged.")

    adapter = output / "adapter"
    model.save_pretrained(str(adapter), safe_serialization=True, save_embedding_layers=False)
    tokenizer.save_pretrained(str(adapter))
    from safetensors.torch import load_file

    if adapter_digest(load_file(str(adapter / "adapter_model.safetensors"))) != trained:
        raise RuntimeError("The saved checkpoint differs from the trained adapter.")
    save_json(adapter / "casebook-run.json", {
        **manifest, "adapter_parameters": sum(tensor.numel() for tensor in tensors.values()),
        "optimizer_steps": trainer.state.global_step, "training_seconds": result.metrics.get("train_runtime"),
        "initial_sha256": initial, "trained_sha256": trained,
        "gpu": torch.cuda.get_device_name(0),
        "packages": {package: version(package) for package in PACKAGES},
    })
    print(f"Saved and verified the adapter at {adapter}")


def restore_adapter(model, folder, provenance):
    from safetensors.torch import load_file
    import torch

    model = attach_adapter(model)
    slots = adapter_slots(model)
    saved = load_file(str(folder / "adapter_model.safetensors"))
    if slots.keys() != saved.keys() or adapter_digest(saved) != provenance["trained_sha256"]:
        raise ValueError("The checkpoint differs from the recorded adapter.")
    with torch.no_grad():
        for name, parameter in slots.items():
            tensor = saved[name]
            if parameter.is_meta or parameter.shape != tensor.shape or parameter.dtype != tensor.dtype:
                raise ValueError(f"Adapter tensor {name} is incompatible with the loaded model.")
            parameter.copy_(tensor)
    if adapter_digest(slots) != provenance["trained_sha256"]:
        raise RuntimeError("The restored adapter differs from the verified checkpoint.")
    return model


def generate_answers(model, tokenizer, questions, path):
    import torch

    answers = read_rows(path) if path.exists() else []
    if [row["id"] for row in answers] != [row["id"] for row in questions[:len(answers)]]:
        raise ValueError(f"Existing answers are out of order in {path}.")
    for item in questions[len(answers):]:
        inputs = tokenizer.apply_chat_template(
            item["messages"], tokenize=True, add_generation_prompt=True, enable_thinking=False,
            reasoning_effort="off", return_tensors="pt", return_dict=True,
        ).to("cuda")
        prompt_tokens = inputs["input_ids"].shape[1]
        if prompt_tokens + 192 > CONTEXT:
            raise ValueError(f"Question {item['id']} exceeds the evaluation context.")
        with torch.inference_mode():
            sequence = model.generate(**inputs, max_new_tokens=192, do_sample=False)
        reply = tokenizer.decode(sequence[0, prompt_tokens:], skip_special_tokens=True)
        answers.append({"id": item["id"], "raw": reply})
        save_text(path, "".join(json.dumps(row) + "\n" for row in answers))
        print(f"{path.name} {len(answers)}/{len(questions)}", flush=True)
    return answers


def evaluate(model, tokenizer, questions, key, suites, output, provenance, protocol):
    model.eval()
    with model.disable_adapter():
        base = generate_answers(model, tokenizer, questions, output / "base-answers.jsonl")
    tuned = generate_answers(model, tokenizer, questions, output / "adapter-answers.jsonl")
    comparison = {"base": score(key, base), "adapter": score(key, tuned)}
    comparison["by_suite"] = {}
    for suite in dict.fromkeys(suites.values()):
        expected = [row for row in key if suites[row["id"]] == suite]
        comparison["by_suite"][suite] = {
            name: score(expected, [row for row in answers if suites[row["id"]] == suite])
            for name, answers in (("base", base), ("adapter", tuned))
        }
    save_json(output / "scores.json", {**comparison, "run": provenance})
    for name in ("base", "adapter"):
        print(f"{name}: {comparison[name]['all_three_correct']}/{len(questions)} matched all checks.")
    if protocol:
        from anadu import verify_agent_claim

        benchmark = runpy.run_path(str(ROOT / "model/protocol-benchmark/casebook-protocol-benchmark.py"))
        benchmark["run_casebook_protocol_benchmark"](
            model, tokenizer, output / "casebook-protocol-benchmark.json", verifier=verify_agent_claim,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot", action="store_true", help="Use the original market-only dataset.")
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("verify-data", help="Check dataset fingerprints without model packages or a GPU.")
    actions.add_parser("fit").add_argument("--output", type=Path, required=True)
    evaluation = actions.add_parser("evaluate")
    evaluation.add_argument("--adapter", type=Path, required=True)
    evaluation.add_argument("--output", type=Path, required=True)
    evaluation.add_argument("--protocol", action="store_true", help="Also run the five seed-only protocol exercises.")
    args = parser.parse_args()

    examples, questions, key, suites, manifest = load_dataset(args.pilot)
    if args.action == "verify-data":
        run = json.loads((DEST / "training-runs.json").read_text(encoding="utf-8"))["runs"]
        reference = run["market_pilot" if args.pilot else "extended"]
        if any(reference[field] != value for field, value in manifest.items()):
            parser.error("The datasets do not match the recorded training fingerprints.")
        print(json.dumps(manifest, indent=2))
        return

    output = args.output.resolve()
    if output.is_relative_to(ROOT):
        parser.error("Use an output directory outside the Casebook checkout.")
    output.mkdir(parents=True, exist_ok=args.action == "evaluate")
    if args.action == "evaluate":
        adapter = args.adapter.resolve()
        provenance = json.loads((adapter / "casebook-run.json").read_text(encoding="utf-8"))
        for field, value in manifest.items():
            if field in {"evaluation_prompts_sha256", "training_counts"} and field not in provenance and args.pilot:
                continue
            if provenance.get(field) != value:
                parser.error(f"The saved adapter has a different {field}.")
        marker = output / "evaluation-run.json"
        inputs = {**manifest, "trained_sha256": provenance["trained_sha256"]}
        if marker.exists():
            if json.loads(marker.read_text(encoding="utf-8")) != inputs:
                parser.error("Use an evaluation output directory for this dataset and adapter.")
        elif any(output.iterdir()):
            parser.error("Use an empty directory for a new evaluation.")
        else:
            save_json(marker, inputs)

    os.environ["CUDA_VISIBLE_DEVICES"] = os.environ.get("CUDA_VISIBLE_DEVICES", "0").split(",")[0]
    os.environ["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.chdir(output)
    model, tokenizer = gpu_model()
    if args.action == "fit":
        fit(model, tokenizer, examples, output, manifest)
    else:
        model = restore_adapter(model, adapter, provenance)
        evaluate(model, tokenizer, questions, key, suites, output, provenance, args.protocol)


if __name__ == "__main__":
    main()
