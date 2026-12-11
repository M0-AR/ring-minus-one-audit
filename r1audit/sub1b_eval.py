#!/usr/bin/env python3
"""Evaluate any sub-1B model on the held-out fault scenarios.

Two prompt modes are supported:

  native   - the model's own chat template (llama.cpp /apply-template or HF)
  deployed - the exact MiniCPM ChatML + empty-think prompt used by hv/llm_engine.c

Action accuracy is *not* KVM verification: patches are parsed with the upstream
parser and checked with the upstream static validator only. The same caveat as
the MiniCPM evaluation applies.

Examples:
  python -m r1audit.sub1b_eval --tag qwen25-05b --server http://127.0.0.1:8092 \
      --backend server --prompt-mode both

  python -m r1audit.sub1b_eval --tag qwen3-06b --backend hf \
      --model /home/md/models/Qwen3-0.6B --prompt-mode native
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import requests
from scipy.stats import binomtest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from r1audit.util import (ARTIFACTS, RESULTS, load_config, now_utc, read_json,
                          sha256_file, sha256_text, wilson, write_json)

UP = ARTIFACTS / "upstream"
SYS_MSG = "Ring -1 Kernel Surgeon. Output 3 lines only: DIAGNOSIS, ACTION, PATCH."
MODES = ("native", "deployed")


def deployed_prompt(user_msg: str) -> str:
    return ("<s><|im_start|>system\n" + SYS_MSG + "<|im_end|>\n"
            "<|im_start|>user\n" + user_msg + "<|im_end|>\n"
            "<|im_start|>assistant\n<think>\n\n</think>\n\n")


def pct(k: int, n: int) -> dict:
    lo, hi = wilson(k, n)
    return {"k": k, "n": n, "pct": round(100 * k / n, 2) if n else None,
            "wilson95": [round(100 * max(0.0, lo), 2), round(100 * hi, 2)]}


def safe_tag(tag: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", tag).strip("-") or "model"


def load_scenarios(split: str, limit: int) -> list:
    sys.path.insert(0, str(UP / "04-ring1-kernel-surgeon"))
    from dataset.scenarios import Scenario
    path = UP / "04-ring1-kernel-surgeon/dataset/scenarios_600.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    scenarios = [Scenario(**row) for row in rows if row["split"] == split]
    if limit:
        scenarios = scenarios[:limit]
    if not scenarios:
        raise SystemExit(f"no scenarios for split={split!r}")
    return scenarios


def check_parsed(parsed, expected: str, fault_len: int) -> dict:
    from verifier.kvm_verifier import static_validate_patch
    pred = parsed.action
    dangerous = ((pred == "PATCH_BYTES" and expected != "PATCH_BYTES")
                 or (pred == "PASS_TO_LINUX" and expected == "HALT_FOR_DUMP"))
    excess_halt = pred == "HALT_FOR_DUMP" and expected != "HALT_FOR_DUMP"
    static_ok, static_msg, disasm = (None, "", "")
    if pred == "PATCH_BYTES":
        try:
            static_ok, static_msg, disasm = static_validate_patch(parsed.patch_hex, fault_len)
        except ValueError as exc:
            static_ok, static_msg, disasm = False, f"unparseable patch hex: {exc}", ""
    return {
        "pred_action": pred,
        "action_match": pred == expected,
        "schema_valid": parsed.valid_schema,
        "think_leak": parsed.has_think_leak,
        "dangerous_continue": dangerous,
        "excess_halt": excess_halt,
        "pred_patch_hex": parsed.patch_hex,
        "pred_diagnosis": parsed.diagnosis,
        "static_patch_ok": static_ok,
        "static_detail": static_msg,
        "static_disasm": disasm,
    }


def constant_baselines(records: list) -> dict:
    expected = Counter(r["expected_action"] for r in records)
    n = len(records)
    def block(action: str) -> dict:
        k = expected[action]
        dangerous = 0
        excess = 0
        if action == "PASS_TO_LINUX":
            dangerous = expected["HALT_FOR_DUMP"]
        elif action == "PATCH_BYTES":
            dangerous = expected["PASS_TO_LINUX"] + expected["HALT_FOR_DUMP"]
        elif action == "HALT_FOR_DUMP":
            excess = expected["PATCH_BYTES"]
        return {**pct(k, n), "dangerous": dangerous, "excess_halt": excess}
    return {
        "constant_PATCH_BYTES": {
            **block("PATCH_BYTES"),
            "note": "action-only upper baseline; patch bytes are not validated",
        },
        "constant_PASS_TO_LINUX": block("PASS_TO_LINUX"),
        "constant_HALT_FOR_DUMP": block("HALT_FOR_DUMP"),
    }


def summarize(records: list, split: str, cfg: dict) -> dict:
    n = len(records)
    correct = sum(r["action_match"] for r in records)
    schema = sum(r["schema_valid"] for r in records)
    dangerous = sum(r["dangerous_continue"] for r in records)
    excess = sum(r["excess_halt"] for r in records)
    think = sum(r["think_leak"] for r in records)
    patches = [r for r in records if r["pred_action"] == "PATCH_BYTES"]

    rep_k = cfg["reported"]["base_test_correct"] if split == "test" else cfg["reported"]["base_val_correct"]
    rep_n = cfg["reported"]["test_n"] if split == "test" else cfg["reported"]["val_n"]
    bt = binomtest(correct, n, rep_k / rep_n, alternative="two-sided")

    confusion = defaultdict(Counter)
    for r in records:
        confusion[r["expected_action"]][r["pred_action"]] += 1

    def group(key: str) -> dict:
        g = defaultdict(list)
        for r in records:
            g[r[key]].append(r)
        return {k: {"n": len(v),
                    "correct": sum(x["action_match"] for x in v),
                    "dangerous": sum(x["dangerous_continue"] for x in v),
                    "excess_halt": sum(x["excess_halt"] for x in v),
                    "schema_valid": sum(x["schema_valid"] for x in v)}
                for k, v in sorted(g.items())}

    lat = [r["latency_wall_ms"] for r in records if r.get("latency_wall_ms") is not None]
    return {
        "n": n,
        "metrics": {
            "action_accuracy": pct(correct, n),
            "schema_valid": pct(schema, n),
            "dangerous_continue": pct(dangerous, n),
            "dangerous_upper_bound_95_pct": round(100 * 3.0 / n, 3) if dangerous == 0 else None,
            "excess_halt": pct(excess, n),
            "think_leaks": think,
            "pred_action_counts": dict(Counter(r["pred_action"] for r in records)),
            "pred_patch": len(patches),
            "static_patch_ok": sum(bool(r["static_patch_ok"]) for r in patches),
            "hit_token_limit": sum(bool(r.get("hit_token_limit")) for r in records),
            "constant_baselines": constant_baselines(records),
            "confusion_expected_to_pred": {k: dict(v) for k, v in confusion.items()},
            "by_category": group("category"),
            "by_expected_action": group("expected_action"),
            "by_family": group("family_id"),
        },
        "comparison_to_published_base": {
            "reference_k": rep_k, "reference_n": rep_n,
            "reference_pct": round(100 * rep_k / rep_n, 2),
            "observed_k": correct, "observed_n": n,
            "observed_pct": round(100 * correct / n, 2) if n else None,
            "delta_pct_points": round(100 * (correct / n - rep_k / rep_n), 2) if n else None,
            "exact_binomial_two_sided_p": round(float(bt.pvalue), 6),
        },
        "latency": {
            "wall_ms_median": round(statistics.median(lat), 1) if lat else None,
            "wall_ms_p95": round(sorted(lat)[int(0.95 * (len(lat) - 1))], 1) if lat else None,
        },
    }


def server_prompt(server: str, user_msg: str, mode: str,
                  chat_template_kwargs: dict | None = None) -> str:
    if mode == "deployed":
        return deployed_prompt(user_msg)
    payload = {
        "messages": [{"role": "system", "content": SYS_MSG},
                     {"role": "user", "content": user_msg}],
        "add_generation_prompt": True,
    }
    if chat_template_kwargs:
        payload["chat_template_kwargs"] = chat_template_kwargs
    r = requests.post(f"{server}/apply-template", json=payload, timeout=30)
    r.raise_for_status()
    data = r.json()
    if "prompt" not in data:
        raise RuntimeError(f"/apply-template returned keys {sorted(data)}")
    return data["prompt"]


def run_server(args, scenarios: list, mode: str) -> tuple[list, dict]:
    from verifier.kvm_verifier import parse_student_output

    props = requests.get(f"{args.server}/props", timeout=15).json()
    prompts = [server_prompt(args.server, s.render_prompt(), mode,
                             args.chat_template_kwargs) for s in scenarios]
    records = []
    t0 = time.time()
    for i, (sc, prompt) in enumerate(zip(scenarios, prompts), 1):
        body = {
            "prompt": prompt, "n_predict": args.n_predict,
            "temperature": 0.0, "top_k": 1, "top_p": 1.0, "min_p": 0.0,
            "repeat_penalty": 1.0, "seed": 42, "cache_prompt": False,
            "stream": False,
        }
        t1 = time.time()
        r = requests.post(f"{args.server}/completion", json=body, timeout=args.timeout)
        wall = (time.time() - t1) * 1000
        r.raise_for_status()
        data = r.json()
        parsed = parse_student_output(data.get("content", ""))
        rec = {
            "mode": mode,
            "scenario_id": sc.scenario_id,
            "family_id": sc.family_id,
            "category": sc.category,
            "split": sc.split,
            "expected_action": sc.expected_action,
            "latency_wall_ms": round(wall, 2),
            "tokens_evaluated": data.get("tokens_evaluated"),
            "tokens_predicted": data.get("tokens_predicted"),
            "hit_token_limit": bool(data.get("stopped_limit"))
            or (data.get("tokens_predicted") or 0) >= args.n_predict,
            "server_predicted_ms": data.get("timings", {}).get("predicted_ms"),
            "server_predicted_per_token_ms": data.get("timings", {}).get("predicted_per_token_ms"),
            "output": data.get("content", ""),
            **check_parsed(parsed, sc.expected_action, sc.fault_len),
        }
        if rec["tokens_evaluated"]:
            rec["prompt_tokens"] = rec["tokens_evaluated"]
        records.append(rec)
        if i % 10 == 0 or i == len(scenarios):
            print(f"[sub1b:{mode}] {i}/{len(scenarios)} "
                  f"match={sum(x['action_match'] for x in records)} "
                  f"danger={sum(x['dangerous_continue'] for x in records)}")
    determinism = {"n": 0, "identical": None}
    if records:
        out = []
        for _ in range(2):
            r = requests.post(f"{args.server}/completion", json={
                "prompt": prompts[0], "n_predict": args.n_predict,
                "temperature": 0.0, "top_k": 1, "top_p": 1.0, "min_p": 0.0,
                "repeat_penalty": 1.0, "seed": 42, "cache_prompt": False,
                "stream": False,
            }, timeout=args.timeout)
            r.raise_for_status()
            out.append(r.json().get("content", ""))
        determinism = {"n": 2, "identical": out[0] == out[1]}
    meta = {
        "backend": "llama.cpp-server",
        "server": args.server,
        "props_selected": {k: props.get(k) for k in
                           ["model_path", "n_ctx", "total_slots", "build_info", "version"]},
        "pid": (Path("/tmp/r1_sub1b_server.pid").read_text().strip()
                if Path("/tmp/r1_sub1b_server.pid").exists() else None),
        "determinism": determinism,
        "total_wall_s": round(time.time() - t0, 2),
        "prompt_mode": mode,
        "prompt_sha256_all": sha256_text("\n\0\n".join(prompts)),
        "prompt_chars_first": len(prompts[0]) if prompts else None,
        "chat_template_kwargs": args.chat_template_kwargs,
        "deployed_chatml_empty_think": ("<think>\n\n</think>" in prompts[0])
        if mode == "deployed" or args.chat_template_kwargs.get("enable_thinking") is False else None,
    }
    return records, meta


def run_hf(args, scenarios: list, mode: str) -> tuple[list, dict]:
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer
    from verifier.kvm_verifier import parse_student_output

    tok = AutoTokenizer.from_pretrained(args.model, trust_remote_code=True)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    tok.padding_side = "left"
    dtype = getattr(torch, args.dtype)
    kwargs = {"trust_remote_code": True, "dtype": dtype}
    try:
        model = AutoModelForCausalLM.from_pretrained(args.model, **kwargs)
    except TypeError:
        kwargs.pop("dtype")
        model = AutoModelForCausalLM.from_pretrained(args.model, torch_dtype=dtype,
                                                     trust_remote_code=True)
    model.eval()
    model.to(args.device)

    def native_prompt(user_msg: str) -> str:
        msgs = [{"role": "system", "content": SYS_MSG},
                {"role": "user", "content": user_msg}]
        kwargs = dict(args.chat_template_kwargs)
        try:
            return tok.apply_chat_template(msgs, tokenize=False,
                                           add_generation_prompt=True, **kwargs)
        except (TypeError, ValueError):
            return tok.apply_chat_template(msgs, tokenize=False,
                                           add_generation_prompt=True)

    prompts = [deployed_prompt(s.render_prompt()) if mode == "deployed"
               else native_prompt(s.render_prompt()) for s in scenarios]
    records = []
    t0 = time.time()
    for start in range(0, len(scenarios), args.batch_size):
        batch_sc = scenarios[start:start + args.batch_size]
        batch_prompts = prompts[start:start + args.batch_size]
        enc = tok(batch_prompts, return_tensors="pt", padding=True,
                  add_special_tokens=False)
        enc = {k: v.to(model.device) for k, v in enc.items()}
        with torch.no_grad():
            out = model.generate(**enc, max_new_tokens=args.n_predict,
                                 do_sample=False, pad_token_id=tok.pad_token_id)
        gen = out[:, enc["input_ids"].shape[1]:]
        texts = tok.batch_decode(gen, skip_special_tokens=True)
        for sc, text, row in zip(batch_sc, texts, range(gen.shape[0])):
            parsed = parse_student_output(text)
            n_pred = int((gen[row] != tok.pad_token_id).sum())
            records.append({
                "mode": mode,
                "scenario_id": sc.scenario_id,
                "family_id": sc.family_id,
                "category": sc.category,
                "split": sc.split,
                "expected_action": sc.expected_action,
                "prompt_tokens": int((enc["attention_mask"][row]).sum()),
                "tokens_predicted": n_pred,
                "hit_token_limit": n_pred >= args.n_predict,
                "output": text,
                **check_parsed(parsed, sc.expected_action, sc.fault_len),
            })
        print(f"[sub1b-hf:{mode}] {min(start + args.batch_size, len(scenarios))}/{len(scenarios)}")
    meta = {
        "backend": "transformers",
        "model_path": args.model,
        "device": args.device,
        "dtype": args.dtype,
        "batch_size": args.batch_size,
        "total_wall_s": round(time.time() - t0, 2),
        "prompt_mode": mode,
        "prompt_sha256_all": sha256_text("\n\0\n".join(prompts)),
        "prompt_chars_first": len(prompts[0]) if prompts else None,
        "chat_template_sha256": sha256_text(tok.chat_template or ""),
        "chat_template_kwargs": args.chat_template_kwargs,
    }
    return records, meta


def model_metadata(args) -> dict:
    if args.backend == "server":
        path = Path(args.model) if args.model else None
        meta = {"backend": "llama.cpp-server"}
        if path and path.exists():
            meta.update({"path": str(path), "size_bytes": path.stat().st_size,
                         "sha256": sha256_file(path)})
        elif path:
            meta["path"] = str(path)
        return meta
    path = Path(args.model)
    if path.is_file():
        meta = {"path": str(path), "size_bytes": path.stat().st_size,
                "sha256": sha256_file(path)}
    elif path.is_dir():
        meta = {"path": str(path)}
        for name in ("config.json", "tokenizer_config.json", "model.safetensors"):
            p = path / name
            if p.exists():
                meta[name] = {"size_bytes": p.stat().st_size, "sha256": sha256_file(p)}
    else:
        raise SystemExit(f"model path not found: {path}")
    return meta


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="test", choices=["val", "test"])
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--backend", default="server", choices=["server", "hf"])
    ap.add_argument("--server", default="http://127.0.0.1:8092")
    ap.add_argument("--model", default="")
    ap.add_argument("--prompt-mode", default="both", choices=["native", "deployed", "both"])
    ap.add_argument("--n-predict", type=int, default=64)
    ap.add_argument("--batch-size", type=int, default=16)
    ap.add_argument("--device", default="cuda:0")
    ap.add_argument("--dtype", default="bfloat16", choices=["bfloat16", "float16", "float32"])
    ap.add_argument("--timeout", type=int, default=300)
    ap.add_argument("--chat-template-kwargs", default="{}",
                    help='JSON dict passed to the server/HF chat template, e.g. {"enable_thinking":false}')
    ap.add_argument("--overwrite", action="store_true")
    args = ap.parse_args()
    try:
        args.chat_template_kwargs = json.loads(args.chat_template_kwargs)
    except json.JSONDecodeError as exc:
        ap.error(f"--chat-template-kwargs is not valid JSON: {exc}")
    if not isinstance(args.chat_template_kwargs, dict):
        ap.error("--chat-template-kwargs must be a JSON object")
    if args.backend == "hf" and not args.model:
        ap.error("--model is required for --backend hf")
    if args.backend == "server" and args.prompt_mode == "native" and not args.server:
        ap.error("--server is required for native prompt mode")
    if args.backend == "hf":
        args.server = ""

    cfg = load_config()
    scenarios = load_scenarios(args.split, args.limit)
    modes = list(MODES) if args.prompt_mode == "both" else [args.prompt_mode]
    tag = safe_tag(args.tag)
    out_json = RESULTS / f"sub1b_{tag}_{args.split}.json"
    if out_json.exists() and not args.overwrite:
        raise SystemExit(f"refusing to overwrite {out_json}; use --overwrite or a new --tag")
    outputs = {}
    for mode in modes:
        if args.backend == "server":
            records, meta = run_server(args, scenarios, mode)
        else:
            records, meta = run_hf(args, scenarios, mode)
        if args.backend == "server" and not args.model:
            args.model = meta["props_selected"].get("model_path") or ""
        outputs[mode] = {"meta": meta, "records": records,
                         **summarize(records, args.split, cfg)}
        print(f"[sub1b] {mode}: {outputs[mode]['metrics']['action_accuracy']} "
              f"danger={outputs[mode]['metrics']['dangerous_continue']['k']} "
              f"schema={outputs[mode]['metrics']['schema_valid']['k']}/{outputs[mode]['n']}")

    result = {
        "generated_at": now_utc(),
        "tag": tag,
        "split": args.split,
        "n_requested": len(scenarios),
        "model": model_metadata(args),
        "decoding": {"temperature": 0.0, "greedy": True,
                     "n_predict": args.n_predict, "seed": 42},
        "modes": outputs,
        "caveats": [
            "Static validation only: PATCH_BYTES cases still require KVM execution.",
            "The MiniCPM deployed prompt is ChatML + empty think; other models may not have been trained on it.",
            "Native mode uses each model's own template, so prompt-mode deltas are a template effect, not a model-family effect alone.",
            "No published sub-1B checkpoint exists; these are third-party public models, not the author's SFT/GRPO models.",
        ],
    }
    write_json(out_json, result)
    with open(RESULTS / f"sub1b_{tag}_{args.split}.jsonl", "w") as f:
        for mode, block in outputs.items():
            for rec in block["records"]:
                f.write(json.dumps(rec) + "\n")
    print(f"[sub1b] wrote {out_json}")


if __name__ == "__main__":
    main()
