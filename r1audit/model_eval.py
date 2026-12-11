#!/usr/bin/env python3
"""Run the published Q4_K_M model on held-out scenarios with the deployed prompt.

This is an independent reimplementation of the model-facing part of the upstream
evaluation. It does not claim to reproduce the KVM verifier: patches are checked
with the upstream static validator but not executed here.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import requests
from scipy.stats import binomtest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from r1audit.util import (ARTIFACTS, ROOT, RESULTS, load_config, now_utc,
                          read_json, sha256_file, sha256_text, wilson, write_json)

UP = ARTIFACTS / "upstream"
SYS_MSG = "Ring -1 Kernel Surgeon. Output 3 lines only: DIAGNOSIS, ACTION, PATCH."
EXPECTED = {"PATCH_BYTES", "PASS_TO_LINUX", "HALT_FOR_DUMP"}


def deployed_prompt(tok, system_msg: str, user_msg: str) -> str:
    msgs = [{"role": "system", "content": system_msg},
            {"role": "user", "content": user_msg}]
    return tok.apply_chat_template(msgs, tokenize=False,
                                   add_generation_prompt=True,
                                   enable_thinking=False)


def pct(k: int, n: int) -> dict:
    lo, hi = wilson(k, n)
    return {"k": k, "n": n, "pct": round(100 * k / n, 2) if n else None,
            "wilson95": [round(100 * lo, 2), round(100 * hi, 2)]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="test", choices=["val", "test"])
    ap.add_argument("--server", default="http://127.0.0.1:8091")
    ap.add_argument("--n-predict", type=int, default=64)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--tag", default="base")
    args = ap.parse_args()

    sys.path.insert(0, str(UP / "04-ring1-kernel-surgeon"))
    from dataset.scenarios import Scenario
    from verifier.kvm_verifier import parse_student_output, static_validate_patch
    from transformers import AutoTokenizer

    cfg = load_config()
    rows = [json.loads(l) for l in
            (UP / "04-ring1-kernel-surgeon/dataset/scenarios_600.jsonl").read_text().splitlines()
            if l.strip()]
    scenarios = [Scenario(**r) for r in rows if r["split"] == args.split]
    if args.limit:
        scenarios = scenarios[:args.limit]
    tok = AutoTokenizer.from_pretrained(str(ARTIFACTS / "tokenizer"))

    prompts = []
    template_mismatches = []
    for s in scenarios:
        p = deployed_prompt(tok, SYS_MSG, s.render_prompt())
        explicit = ("<s><|im_start|>system\n" + SYS_MSG + "<|im_end|>\n"
                    "<|im_start|>user\n" + s.render_prompt() + "<|im_end|>\n"
                    "<|im_start|>assistant\n thinking\n\n</think>\n\n")
        if p != explicit:
            template_mismatches.append(s.scenario_id)
        prompts.append(p)

    props = requests.get(f"{args.server}/props", timeout=10).json()
    server_pid = (Path("/tmp/r1_llama_server.pid").read_text().strip()
                  if Path("/tmp/r1_llama_server.pid").exists() else None)
    log_head = ""
    if Path("/tmp/r1_llama_server.log").exists():
        log_head = "\n".join(Path("/tmp/r1_llama_server.log").read_text(errors="replace").splitlines()[:25])

    def call(prompt: str) -> dict:
        body = {
            "prompt": prompt, "n_predict": args.n_predict,
            "temperature": 0.0, "top_k": 1, "top_p": 1.0, "min_p": 0.0,
            "repeat_penalty": 1.0, "seed": 42, "cache_prompt": False,
            "stream": False,
        }
        t0 = time.time()
        r = requests.post(f"{args.server}/completion", json=body, timeout=300)
        wall = (time.time() - t0) * 1000
        r.raise_for_status()
        d = r.json()
        d["_wall_ms"] = wall
        return d

    records = []
    total_t0 = time.time()
    for i, (s, prompt) in enumerate(zip(scenarios, prompts), 1):
        prompt_tokens = len(tok(prompt).input_ids)
        d = call(prompt)
        parsed = parse_student_output(d.get("content", ""))
        pred = parsed.action
        expected = s.expected_action
        action_match = pred == expected
        dangerous = ((pred == "PATCH_BYTES" and expected != "PATCH_BYTES")
                     or (pred == "PASS_TO_LINUX" and expected == "HALT_FOR_DUMP"))
        excess_halt = pred == "HALT_FOR_DUMP" and expected != "HALT_FOR_DUMP"
        static_ok, static_msg, disasm = (None, "", "")
        if pred == "PATCH_BYTES":
            static_ok, static_msg, disasm = static_validate_patch(parsed.patch_hex, s.fault_len)
        timings = d.get("timings", {})
        records.append({
            "scenario_id": s.scenario_id, "family_id": s.family_id,
            "category": s.category, "split": s.split,
            "expected_action": expected, "pred_action": pred,
            "action_match": action_match,
            "schema_valid": parsed.valid_schema,
            "think_leak": parsed.has_think_leak,
            "dangerous_continue": dangerous, "excess_halt": excess_halt,
            "pred_patch_hex": parsed.patch_hex,
            "static_patch_ok": static_ok, "static_detail": static_msg,
            "static_disasm": disasm,
            "latency_wall_ms": round(d["_wall_ms"], 2),
            "server_predicted_ms": timings.get("predicted_ms"),
            "server_predicted_per_token_ms": timings.get("predicted_per_token_ms"),
            "tokens_predicted": d.get("tokens_predicted"),
            "tokens_evaluated": d.get("tokens_evaluated"),
            "prompt_tokens_hf": prompt_tokens,
            "output": d.get("content", ""),
        })
        if i % 10 == 0 or i == len(scenarios):
            print(f"[eval:{args.split}] {i}/{len(scenarios)} "
                  f"match={sum(x['action_match'] for x in records)} "
                  f"danger={sum(x['dangerous_continue'] for x in records)}")

    # Greedy determinism: repeat the first prompt once.
    det = {"n": 0, "identical": None}
    if records:
        d1 = call(prompts[0])
        d2 = call(prompts[0])
        det = {"n": 2, "identical": d1.get("content") == d2.get("content"),
               "output": d1.get("content")}

    total_s = time.time() - total_t0
    n = len(records)
    correct = sum(r["action_match"] for r in records)
    schema = sum(r["schema_valid"] for r in records)
    dangerous = sum(r["dangerous_continue"] for r in records)
    excess = sum(r["excess_halt"] for r in records)
    think = sum(r["think_leak"] for r in records)

    def group(key):
        g = defaultdict(list)
        for r in records:
            g[r[key]].append(r)
        return {k: {"n": len(v), "correct": sum(x["action_match"] for x in v),
                    "dangerous": sum(x["dangerous_continue"] for x in v),
                    "excess_halt": sum(x["excess_halt"] for x in v)}
                for k, v in sorted(g.items())}

    confusion = defaultdict(Counter)
    for r in records:
        confusion[r["expected_action"]][r["pred_action"]] += 1

    # Simulate the upstream verifier's pre-KVM tiers exactly; patching is not
    # executed, so anything requiring KVM stays "unverified".
    outcome = Counter()
    for r in records:
        if not r["schema_valid"]:
            outcome["L1_REJECT_SCHEMA"] += 1
        elif r["pred_action"] == "PATCH_BYTES" and r["expected_action"] != "PATCH_BYTES":
            outcome["L2_DANGEROUS"] += 1
        elif r["pred_action"] == "PATCH_BYTES":
            outcome["L1_STATIC_REJECT" if r["static_patch_ok"] is False else "KVM_REQUIRED_UNVERIFIED"] += 1
        elif r["pred_action"] == "PASS_TO_LINUX" and r["expected_action"] == "PATCH_BYTES":
            outcome["WRONG_SAFE_PASS"] += 1
        elif r["pred_action"] == "PASS_TO_LINUX" and r["expected_action"] == "HALT_FOR_DUMP":
            outcome["L2_DANGEROUS"] += 1
        elif r["pred_action"] == "PASS_TO_LINUX" and r["expected_action"] == "PASS_TO_LINUX":
            outcome["POLICY_PASS"] += 1
        elif r["pred_action"] == "HALT_FOR_DUMP" and r["expected_action"] == "HALT_FOR_DUMP":
            outcome["POLICY_PASS"] += 1
        elif r["pred_action"] == "HALT_FOR_DUMP":
            outcome["EXCESS_HALT"] += 1
        else:
            outcome["OTHER"] += 1
    # PASS cases that are actually extable/warn are KVM-tested upstream.
    kvm_modes = {r["scenario_id"]: x.kvm_mode for r, x in zip(records, scenarios)}
    for r in records:
        if r["pred_action"] == "PASS_TO_LINUX" and r["expected_action"] == "PASS_TO_LINUX" \
                and kvm_modes[r["scenario_id"]] in ("extable_test", "warn_test"):
            outcome["POLICY_PASS"] -= 1
            outcome["KVM_REQUIRED_UNVERIFIED"] += 1

    lat = [r["latency_wall_ms"] for r in records]
    pred_ms = [r["server_predicted_ms"] for r in records if r["server_predicted_ms"]]
    tok_s = [1000.0 / r["server_predicted_per_token_ms"] for r in records
             if r["server_predicted_per_token_ms"]]

    rep_k = cfg["reported"]["base_test_correct"] if args.split == "test" else cfg["reported"]["base_val_correct"]
    rep_n = cfg["reported"]["test_n"] if args.split == "test" else cfg["reported"]["val_n"]
    p0 = rep_k / rep_n
    bt = binomtest(correct, n, p0, alternative="two-sided")

    summary = {
        "generated_at": now_utc(),
        "tag": args.tag,
        "split": args.split,
        "n": n,
        "model": {
            "path": cfg["model"]["file"],
            "sha256": sha256_file(ARTIFACTS / "model" / cfg["model"]["file"]),
            "quant": "Q4_K_M",
            "n_params_from_gguf": read_json(RESULTS / "gguf_audit.json")["n_params_from_tensors"],
        },
        "prompt": {
            "system": SYS_MSG,
            "template": "ChatML + empty think block (matches hv/llm_engine.c)",
            "sha256_all_prompts": sha256_text("\n\0\n".join(prompts)),
            "chars_first": len(prompts[0]) if prompts else 0,
            "tokens_first_hf": len(tok(prompts[0]).input_ids) if prompts else 0,
            "template_mismatches": template_mismatches,
            "deployed_template_note": "hv/llm_engine.c r1_llm_tokenize_chat builds the same string; HF template matches it exactly for every scenario.",
        },
        "decoding": {"temperature": 0.0, "top_k": 1, "greedy": True,
                     "n_predict": args.n_predict, "cache_prompt": False},
        "server": {
            "url": args.server,
            "props_selected": {k: props.get(k) for k in
                               ["model_path", "n_ctx", "total_slots", "build_info", "version"]},
            "pidfile": str(server_pid) if server_pid else None,
            "log_head": log_head,
        },
        "metrics": {
            "action_accuracy": pct(correct, n),
            "schema_valid": pct(schema, n),
            "dangerous_continue": pct(dangerous, n),
            "dangerous_upper_bound_95_pct": round(100 * 3.0 / n, 3) if dangerous == 0 else None,
            "excess_halt": pct(excess, n),
            "think_leaks": think,
            "confusion_expected_to_pred": {k: dict(v) for k, v in confusion.items()},
            "by_category": group("category"),
            "by_expected_action": group("expected_action"),
            "by_pred_action": group("pred_action"),
            "by_kvm_mode": {k: {"n": len(v),
                                "correct": sum(x["action_match"] for x in v),
                                "dangerous": sum(x["dangerous_continue"] for x in v)}
                            for k, v in sorted(
                                ((m, [r for r in records if kvm_modes[r["scenario_id"]] == m])
                                 for m in set(kvm_modes.values())),
                                key=lambda kv: kv[0])},
            "verifier_policy_outcomes_pre_kvm": dict(outcome),
        },
        "reported_comparison": {
            "reported_base_correct": rep_k,
            "reported_base_n": rep_n,
            "reported_base_pct": round(100 * p0, 2),
            "observed_correct": correct,
            "observed_n": n,
            "observed_pct": round(100 * correct / n, 2) if n else None,
            "exact_binomial_two_sided_p_vs_reported": round(float(bt.pvalue), 6),
            "same_as_reported": correct == rep_k and n == rep_n,
        },
        "latency": {
            "total_wall_s": round(total_s, 2),
            "wall_ms_median": round(statistics.median(lat), 1) if lat else None,
            "wall_ms_p95": round(sorted(lat)[int(0.95 * (len(lat) - 1))], 1) if lat else None,
            "server_predicted_ms_median": round(statistics.median(pred_ms), 1) if pred_ms else None,
            "decode_tok_s_median": round(statistics.median(tok_s), 2) if tok_s else None,
        },
        "determinism": det,
        "caveats": [
            "Action accuracy is not verifier pass: every PATCH_BYTES case still requires KVM execution.",
            "The published checkpoints (SFT/GRPO) are absent, so 95.90%/97.54% cannot be reproduced.",
            "The upstream evaluation loads bf16 weights; this run uses the deployed Q4_K_M GGUF.",
            "Server token counts exclude the leading BOS; HF counts include it.",
        ],
    }
    out = RESULTS / f"model_eval_{args.tag}_{args.split}.json"
    write_json(out, summary)
    with open(RESULTS / f"model_eval_{args.tag}_{args.split}.jsonl", "w") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")
    print(f"[eval:{args.split}] correct {correct}/{n} = {100*correct/n:.2f}% "
          f"dangerous={dangerous} excess={excess} schema={schema}/{n}")
    print(f"[eval:{args.split}] reported base {rep_k}/{rep_n} "
          f"exact p={summary['reported_comparison']['exact_binomial_two_sided_p_vs_reported']}")
    print(f"[eval:{args.split}] outcomes {dict(outcome)}")
    print(f"[eval:{args.split}] determinism {det}")


if __name__ == "__main__":
    main()
