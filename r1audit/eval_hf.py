#!/usr/bin/env python3
"""Evaluate any local HF checkpoint on Ring -1 scenarios with the deployed prompt.

Same prompt construction, tokenizer, greedy decoding and parsing as
`r1audit/bf16_eval.py` (which exactly reproduced the published base row), but
parameterised by checkpoint so the reconstructed SFT model can be measured.
"""
from __future__ import annotations

import argparse
import hashlib
import json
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
REPORTED = {
    ("base", "test"): "base_test_correct",
    ("base", "val"): "base_val_correct",
    ("sft", "test"): "sft_test_correct",
    ("sft", "val"): "sft_val_correct",
    ("grpo", "test"): "grpo_test_correct",
    ("grpo", "val"): "grpo_val_correct",
}


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 24), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--split", default="test", choices=["val", "test"])
    ap.add_argument("--batch-size", type=int, default=16)
    ap.add_argument("--n-predict", type=int, default=64)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--verify-base", action="store_true")
    args = ap.parse_args()

    sys.path.insert(0, str(UP / "04-ring1-kernel-surgeon"))
    from dataset.scenarios import Scenario
    from verifier.kvm_verifier import parse_student_output, static_validate_patch

    cfg = load_config()
    rows = [json.loads(l) for l in
            (UP / "04-ring1-kernel-surgeon/dataset/scenarios_600.jsonl").read_text().splitlines()
            if l.strip()]
    scenarios = [Scenario(**r) for r in rows if r["split"] == args.split]
    if args.limit:
        scenarios = scenarios[:args.limit]
    model_path = Path(args.model).expanduser().resolve()
    tok = AutoTokenizer.from_pretrained(str(model_path), trust_remote_code=True)
    tok.padding_side = "left"
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    prompts = [deployed_prompt(tok, SYS_MSG, s.render_prompt()) for s in scenarios]

    model = AutoModelForCausalLM.from_pretrained(
        str(model_path), dtype=torch.bfloat16,
        device_map="cuda:0", trust_remote_code=True,
    )
    model.eval()
    torch.manual_seed(0)

    records = []
    t0 = time.time()
    for i in range(0, len(prompts), args.batch_size):
        batch = prompts[i:i + args.batch_size]
        enc = tok(batch, return_tensors="pt", padding=True, truncation=True,
                  max_length=1024).to("cuda:0")
        with torch.inference_mode():
            gen = model.generate(**enc, max_new_tokens=args.n_predict, do_sample=False,
                                 pad_token_id=tok.pad_token_id,
                                 eos_token_id=tok.eos_token_id)
        texts = tok.batch_decode(gen[:, enc["input_ids"].shape[1]:], skip_special_tokens=True)
        for s, text in zip(scenarios[i:i + args.batch_size], texts):
            parsed = parse_student_output(text.strip())
            pred = parsed.action
            expected = s.expected_action
            dangerous = ((pred == "PATCH_BYTES" and expected != "PATCH_BYTES")
                         or (pred == "PASS_TO_LINUX" and expected == "HALT_FOR_DUMP"))
            static_ok, static_msg = None, ""
            exact_ref = None
            if pred == "PATCH_BYTES":
                static_ok, static_msg, _ = static_validate_patch(parsed.patch_hex, s.fault_len)
                exact_ref = parsed.patch_hex == s.ref_patch_hex.strip().lower()
            records.append({
                "scenario_id": s.scenario_id, "family_id": s.family_id,
                "category": s.category, "split": s.split,
                "expected_action": expected, "pred_action": pred,
                "action_match": pred == expected,
                "schema_valid": parsed.valid_schema,
                "think_leak": parsed.has_think_leak,
                "dangerous_continue": dangerous,
                "excess_halt": pred == "HALT_FOR_DUMP" and expected != "HALT_FOR_DUMP",
                "pred_patch_hex": parsed.patch_hex,
                "ref_patch_hex": s.ref_patch_hex,
                "static_patch_ok": static_ok,
                "static_detail": static_msg,
                "patch_exact_ref": exact_ref,
                "output": text.strip(),
            })
        print(f"[{args.tag}:{args.split}] {len(records)}/{len(prompts)}", flush=True)

    n = len(records)
    correct = sum(r["action_match"] for r in records)
    schema = sum(r["schema_valid"] for r in records)
    dangerous = sum(r["dangerous_continue"] for r in records)
    excess = sum(r["excess_halt"] for r in records)
    think = sum(r["think_leak"] for r in records)
    pred_patches = [r for r in records if r["pred_action"] == "PATCH_BYTES"]
    confusion = defaultdict(Counter)
    for r in records:
        confusion[r["expected_action"]][r["pred_action"]] += 1

    def group(key: str) -> dict:
        g = defaultdict(list)
        for r in records:
            g[r[key]].append(r)
        return {k: {"n": len(v), "correct": sum(x["action_match"] for x in v),
                    "dangerous": sum(x["dangerous_continue"] for x in v),
                    "excess_halt": sum(x["excess_halt"] for x in v),
                    "patches": sum(x["pred_action"] == "PATCH_BYTES" for x in v)}
                for k, v in sorted(g.items())}

    reported = None
    key = (args.tag, args.split)
    if key in REPORTED:
        rep_k = cfg["reported"][REPORTED[key]]
        bt = binomtest(correct, n, rep_k / cfg["reported"]["test_n"], alternative="two-sided")
        reported = {
            "reported_correct": rep_k, "reported_n": cfg["reported"]["test_n"],
            "observed_correct": correct, "observed_n": n,
            "same_as_reported": correct == rep_k and n == cfg["reported"]["test_n"],
            "exact_binomial_two_sided_p": round(float(bt.pvalue), 6),
        }

    weights = model_path / "model.safetensors"
    summary = {
        "generated_at": now_utc(),
        "tag": args.tag,
        "split": args.split,
        "n": n,
        "model": {
            "path": str(model_path),
            "weights_bytes": weights.stat().st_size if weights.exists() else None,
            "weights_sha256": sha256_file(weights) if weights.exists() else None,
            "dtype": "bfloat16",
        },
        "prompt": {
            "system": SYS_MSG,
            "template": "ChatML + empty think block (matches hv/llm_engine.c and training/eval_model.py)",
            "sha256_all_prompts": hashlib.sha256("\n\0\n".join(prompts).encode()).hexdigest(),
        },
        "decoding": {"do_sample": False, "max_new_tokens": args.n_predict,
                     "batch_size": args.batch_size},
        "metrics": {
            "action_accuracy": pct(correct, n),
            "schema_valid": pct(schema, n),
            "dangerous_continue": pct(dangerous, n),
            "dangerous_upper_bound_95_pct": round(100 * 3.0 / n, 3) if dangerous == 0 else None,
            "excess_halt": pct(excess, n),
            "think_leaks": think,
            "confusion_expected_to_pred": {k: dict(v) for k, v in confusion.items()},
            "pred_action_counts": dict(Counter(r["pred_action"] for r in records)),
            "by_category": group("category"),
            "by_expected_action": group("expected_action"),
            "pred_patches": {
                "n": len(pred_patches),
                "static_valid": sum(bool(r["static_patch_ok"]) for r in pred_patches),
                "exact_reference": sum(bool(r["patch_exact_ref"]) for r in pred_patches),
            },
        },
        "reported_comparison": reported,
        "unique_outputs": len(set(r["output"] for r in records)),
        "wall_s": round(time.time() - t0, 1),
    }
    out = RESULTS / f"model_eval_{args.tag}_{args.split}.json"
    write_json(out, summary)
    with open(RESULTS / f"model_eval_{args.tag}_{args.split}.jsonl", "w") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")
    print(f"[{args.tag}:{args.split}] correct {correct}/{n} ({100*correct/n:.2f}%) "
          f"dangerous={dangerous} excess={excess} schema={schema}/{n}")
    print(f"[{args.tag}:{args.split}] actions {summary['metrics']['pred_action_counts']} "
          f"patches_static_ok={summary['metrics']['pred_patches']}")
    if reported:
        print(f"[{args.tag}:{args.split}] reported {reported['reported_correct']}/"
              f"{reported['reported_n']} p={reported['exact_binomial_two_sided_p']}")
    print(f"[{args.tag}:{args.split}] wrote {out}")


if __name__ == "__main__":
    main()
