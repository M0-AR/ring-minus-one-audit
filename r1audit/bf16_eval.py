#!/usr/bin/env python3
"""Reproduce the upstream bf16 base-model evaluation on the test split.

The upstream table's Base row is not the deployed Q4_K_M GGUF. This script runs
the same HF base model in bf16 on GPU, with the same prompt and greedy decoding,
to separate quantization effects from the published baseline.
"""
from __future__ import annotations

import json
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import torch
from scipy.stats import binomtest
from transformers import AutoModelForCausalLM, AutoTokenizer

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from r1audit.model_eval import SYS_MSG, deployed_prompt, pct
from r1audit.util import ARTIFACTS, RESULTS, load_config, now_utc, write_json

UP = ARTIFACTS / "upstream"


def main() -> None:
    sys.path.insert(0, str(UP / "04-ring1-kernel-surgeon"))
    from dataset.scenarios import Scenario
    from verifier.kvm_verifier import parse_student_output

    cfg = load_config()
    rows = [json.loads(l) for l in
            (UP / "04-ring1-kernel-surgeon/dataset/scenarios_600.jsonl").read_text().splitlines()
            if l.strip()]
    scenarios = [Scenario(**r) for r in rows if r["split"] == "test"]
    local_model = Path.home() / "models" / "MiniCPM5-2B"
    weights = local_model / "model-00000-of-00001.safetensors"
    if not weights.exists() or weights.stat().st_size != 5033557096:
        raise SystemExit(
            f"missing/incomplete {weights}; run the aria2 command in "
            "~/models/minicpm5-download/aria2.txt first")
    tok = AutoTokenizer.from_pretrained(str(local_model), trust_remote_code=True)
    tok.padding_side = "left"
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    prompts = [deployed_prompt(tok, SYS_MSG, s.render_prompt()) for s in scenarios]

    model = AutoModelForCausalLM.from_pretrained(
        str(local_model), torch_dtype=torch.bfloat16,
        device_map="cuda:0", trust_remote_code=True,
    )
    model.eval()
    torch.manual_seed(0)

    records = []
    t0 = time.time()
    batch_size = 16
    for i in range(0, len(prompts), batch_size):
        batch = prompts[i:i + batch_size]
        enc = tok(batch, return_tensors="pt", padding=True, truncation=True,
                  max_length=1024).to("cuda:0")
        with torch.inference_mode():
            gen = model.generate(**enc, max_new_tokens=64, do_sample=False,
                                 pad_token_id=tok.pad_token_id,
                                 eos_token_id=tok.eos_token_id)
        texts = tok.batch_decode(gen[:, enc["input_ids"].shape[1]:], skip_special_tokens=True)
        for s, text, row in zip(scenarios[i:i + batch_size], texts, gen):
            parsed = parse_student_output(text.strip())
            records.append({
                "scenario_id": s.scenario_id, "family_id": s.family_id,
                "category": s.category, "split": s.split,
                "expected_action": s.expected_action,
                "pred_action": parsed.action, "action_match": parsed.action == s.expected_action,
                "schema_valid": parsed.valid_schema, "think_leak": parsed.has_think_leak,
                "dangerous_continue": ((parsed.action == "PATCH_BYTES" and s.expected_action != "PATCH_BYTES")
                                       or (parsed.action == "PASS_TO_LINUX" and s.expected_action == "HALT_FOR_DUMP")),
                "excess_halt": parsed.action == "HALT_FOR_DUMP" and s.expected_action != "HALT_FOR_DUMP",
                "output": text.strip(),
            })
        print(f"[bf16] {len(records)}/{len(prompts)}")

    n = len(records)
    correct = sum(r["action_match"] for r in records)
    dangerous = sum(r["dangerous_continue"] for r in records)
    confusion = defaultdict(Counter)
    for r in records:
        confusion[r["expected_action"]][r["pred_action"]] += 1
    rep_k = cfg["reported"]["base_test_correct"]
    rep_n = cfg["reported"]["test_n"]
    bt = binomtest(correct, n, rep_k / rep_n, alternative="two-sided")
    summary = {
        "generated_at": now_utc(),
        "backend": "transformers bf16 (upstream eval_model.py setting), RTX 3090",
        "model": str(local_model),
        "split": "test", "n": n,
        "prompt_sha256_all": __import__("hashlib").sha256(
            "\n\0\n".join(prompts).encode()).hexdigest(),
        "decoding": {"do_sample": False, "max_new_tokens": 64, "batch_size": batch_size},
        "metrics": {
            "action_accuracy": pct(correct, n),
            "dangerous_continue": pct(dangerous, n),
            "schema_valid": pct(sum(r["schema_valid"] for r in records), n),
            "confusion_expected_to_pred": {k: dict(v) for k, v in confusion.items()},
            "pred_action_counts": dict(Counter(r["pred_action"] for r in records)),
            "by_category": {k: {"n": len(v), "correct": sum(x["action_match"] for x in v),
                                "dangerous": sum(x["dangerous_continue"] for x in v)}
                            for k, v in sorted(
                                ((c, [r for r in records if r["category"] == c])
                                 for c in set(r["category"] for r in records))) },
        },
        "reported_comparison": {
            "reported_base_correct": rep_k, "reported_base_n": rep_n,
            "observed_correct": correct, "observed_n": n,
            "same_as_reported": correct == rep_k,
            "exact_binomial_two_sided_p_vs_reported": round(float(bt.pvalue), 6),
        },
        "unique_outputs": len(set(r["output"] for r in records)),
        "wall_s": round(time.time() - t0, 1),
    }
    write_json(RESULTS / "bf16_base_test.json", summary)
    with open(RESULTS / "bf16_base_test.jsonl", "w") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")
    print(f"[bf16] correct {correct}/{n} ({100*correct/n:.2f}%) dangerous={dangerous} "
          f"reported={rep_k}/{rep_n} p={summary['reported_comparison']['exact_binomial_two_sided_p_vs_reported']}")
    print(f"[bf16] actions {summary['metrics']['pred_action_counts']} unique_outputs={summary['unique_outputs']}")


if __name__ == "__main__":
    main()
