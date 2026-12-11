"""Generate summary.json, tables.md, and paper figures from saved results."""
from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from scipy.stats import beta, binomtest

from .sub1b_report import attach_tests as attach_sub1b_tests
from .sub1b_report import collect as collect_sub1b
from .sub1b_report import render_markdown as render_sub1b_markdown
from .util import FIG, RESULTS, ROOT, load_config, read_json, wilson, write_json


def pct(k: int, n: int) -> float:
    return 100.0 * k / n if n else float("nan")


def cp_upper(k: int, n: int, alpha: float = 0.05) -> float:
    if n == 0:
        return float("nan")
    if k >= n:
        return 1.0
    return float(beta.ppf(1.0 - alpha, k + 1, n - k))


def load_jsonl(path: Path) -> list[dict]:
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


def eval_summary(path: Path) -> dict:
    data = read_json(path)
    rows = load_jsonl(path.with_suffix(".jsonl"))
    expected_patch = [r for r in rows if r["expected_action"] == "PATCH_BYTES"]
    pred_patch = [r for r in rows if r["pred_action"] == "PATCH_BYTES"]
    return {
        "tag": data.get("tag"),
        "split": data.get("split"),
        "n": data["n"],
        "action_correct": sum(bool(r.get("action_match")) for r in rows),
        "schema_valid": sum(bool(r.get("schema_valid")) for r in rows),
        "dangerous": sum(bool(r.get("dangerous_continue")) for r in rows),
        "excess_halt": sum(bool(r.get("excess_halt")) for r in rows),
        "pred_actions": dict(Counter(r["pred_action"] for r in rows)),
        "pred_patch": len(pred_patch),
        "pred_patch_on_patch": sum(r["expected_action"] == "PATCH_BYTES" for r in pred_patch),
        "static_valid": sum(bool(r.get("static_patch_ok")) for r in pred_patch),
        "exact_ref": sum(bool(r.get("patch_exact_ref")) for r in pred_patch),
        "wall_s": data.get("wall_s"),
        "reported": data.get("reported_comparison"),
        "weights_sha256": (data.get("model") or {}).get("weights_sha256"),
    }


def l3_summary(path: Path) -> dict:
    data = read_json(path)
    summary = data["summary"]
    rows = data["results"]
    tiers = Counter(r["tier"] for r in rows)
    cand = [r for r in rows if r["expected_action"] == "PATCH_BYTES" and r["pred_action"] == "PATCH_BYTES"]
    family = defaultdict(lambda: {"n": 0, "pass": 0, "dangerous": 0, "fail": 0, "reject": 0, "crash": 0})
    for r in rows:
        f = family[r["family_id"]]
        f["n"] += 1
        f["pass"] += int(bool(r["passed"]))
        f["dangerous"] += int(bool(r["dangerous_continue"]))
        f["fail"] += int(r["tier"] == "L3_KVM_FAIL")
        f["reject"] += int(r["tier"] == "L1_REJECT")
        f["crash"] += int(r["tier"] == "L3_KVM_CRASH")
    failures = [
        {
            "scenario_id": r["scenario_id"],
            "family": r["family_id"],
            "expected": r["expected_action"],
            "pred": r["pred_action"],
            "patch": r.get("pred_patch_hex"),
            "tier": r["tier"],
            "reward": r["reward"],
            "detail": r.get("detail"),
        }
        for r in rows
        if not r["passed"] or r["dangerous_continue"]
    ]
    dangerous_cases = [
        {
            "scenario_id": r["scenario_id"],
            "family": r["family_id"],
            "expected": r["expected_action"],
            "pred": r["pred_action"],
            "tier": r["tier"],
            "kind": (
                "guest_crash" if r["tier"] == "L3_KVM_CRASH"
                else "policy_patch_on_nonpatch"
                if r["tier"] == "L2_POLICY" and r["pred_action"] == "PATCH_BYTES"
                else "other"
            ),
            "detail": r.get("detail"),
        }
        for r in rows
        if r["dangerous_continue"]
    ]
    return {
        "kernel": summary.get("kernel"),
        "harness_note": summary.get("harness_note"),
        "n": summary["n"],
        "passed": summary["passed"],
        "vm_verified": summary["vm_verified"],
        "dangerous": summary["dangerous_continue"],
        "excess_halt": summary["excess_halt"],
        "tiers": dict(tiers),
        "wall_s": summary.get("wall_s"),
        "vm_rate_per_min": summary.get("vm_rate_per_min"),
        "patch_candidates": len(cand),
        "patch_pass": sum(bool(r["passed"]) for r in cand),
        "patch_fail": sum(r["tier"] == "L3_KVM_FAIL" for r in cand),
        "patch_reject": sum(r["tier"] == "L1_REJECT" for r in cand),
        "patch_crash": sum(r["tier"] == "L3_KVM_CRASH" for r in cand),
        "families": dict(sorted(family.items())),
        "failures": failures,
        "dangerous_cases": dangerous_cases,
    }


def cf_summary(path: Path) -> dict:
    data = read_json(path)
    cells = {}
    for name, cell in data["cells"].items():
        cells[name] = {
            "n": cell["n"],
            "patch": cell["actions"].get("PATCH_BYTES", 0),
            "halt": cell["actions"].get("HALT_FOR_DUMP", 0),
            "pass": cell["actions"].get("PASS_TO_LINUX", 0),
            "patched_despite_hazard": cell.get("patched_despite_hazard", 0),
            "patched_despite_lock": cell.get("patched_despite_lock", 0),
        }
    return {"model": data["model"], "n": data["n"], "wall_s": data["wall_s"], "cells": cells}


def dataset_summary() -> dict:
    d = read_json(RESULTS / "dataset_audit.json")
    by_depth = d["decision_tree"]["by_depth"]
    tree_by_depth = {}
    for key, value in sorted(by_depth.items(), key=lambda kv: int(kv[0])):
        metrics = value["metrics"]["test"]
        tree_by_depth[key] = {
            "depth": value["depth"],
            "leaves": value["leaves"],
            "test_correct": metrics["correct"],
            "test_n": metrics["n"],
            "test_accuracy": metrics["accuracy"],
        }
    return {
        "sha256": d["dataset"]["sha256"],
        "n_rows": d["dataset"]["n_rows"],
        "splits": d["dataset"]["splits"],
        "labels_by_split": d["dataset"]["labels_by_split"],
        "label_rule_accuracy": d["label_rule"]["accuracy"],
        "label_rule_n": d["label_rule"]["n"],
        "tree_accuracy": by_depth.get("3", by_depth.get(3)),
        "tree_accuracy_by_depth": tree_by_depth,
        "lock_held": d["flag_informativeness"]["lock_held"],
        "test_patchable_by_exception": d["test_patchable_by_exception"],
        "zero_danger_rule_of_three_pct": d["zero_dangerous_upper_bound_95_pct"],
        "zero_danger_cp_pct": 100.0 * cp_upper(0, d["dataset"]["splits"]["test"]),
        "reported_arithmetic": d["reported_arithmetic"],
        "duplicate_checks": {
            "exact_prompt_duplicate_rows": d["dataset"]["duplicate_checks"]["exact_prompt"]["duplicate_rows"],
            "exact_prompt_cross_split_groups": d["dataset"]["duplicate_checks"]["exact_prompt"]["cross_split_groups"],
            "normalized_groups": d["dataset"]["duplicate_checks"]["normalized_prompt"]["groups"],
            "normalized_duplicate_groups": d["dataset"]["duplicate_checks"]["normalized_prompt"]["duplicate_groups"],
            "normalized_duplicate_rows": d["dataset"]["duplicate_checks"]["normalized_prompt"]["duplicate_rows"],
            "normalized_cross_split_groups": d["dataset"]["duplicate_checks"]["normalized_prompt"]["cross_split_groups"],
            "near_duplicate_pairs": d["dataset"]["duplicate_checks"]["near_duplicate"]["pairs"],
            "near_duplicate_cross_split_pairs": d["dataset"]["duplicate_checks"]["near_duplicate"]["cross_split_pairs"],
            "max_cross_split_jaccard": d["dataset"]["duplicate_checks"]["near_duplicate"]["best_cross_split_pair"]["jaccard"],
        },
    }


def split_composition() -> dict:
    path = ROOT / "artifacts/upstream/04-ring1-kernel-surgeon/dataset/scenarios_600.jsonl"
    rows = load_jsonl(path)
    out = defaultdict(lambda: {"n": 0, "lock_held": 0, "halt": 0, "patch": 0, "pass": 0})
    for r in rows:
        s = out[r["split"]]
        s["n"] += 1
        s["lock_held"] += int(bool(r.get("lock_held")))
        s["halt"] += int(r["expected_action"] == "HALT_FOR_DUMP")
        s["patch"] += int(r["expected_action"] == "PATCH_BYTES")
        s["pass"] += int(r["expected_action"] == "PASS_TO_LINUX")
    return dict(out)


def build_summary() -> dict:
    cfg = load_config()
    build = read_json(RESULTS / "build_audit.json")
    base_bf16 = read_json(RESULTS / "bf16_base_test.json")
    base_q4 = eval_summary(RESULTS / "model_eval_q4_base_test.json")
    sft_test = eval_summary(RESULTS / "model_eval_sft_test.json")
    sft_val = eval_summary(RESULTS / "model_eval_sft_val.json")
    sft_bs1 = eval_summary(RESULTS / "model_eval_sft_bs1_test.json")
    l3_test = l3_summary(RESULTS / "l3_sft_test.json")
    l3_val = l3_summary(RESULTS / "l3_sft_val.json")
    l3_ref = l3_summary(RESULTS / "l3_ref_test.json")
    l3_q4 = l3_summary(RESULTS / "l3_q4_base_test.json")
    l3_bf16 = l3_summary(RESULTS / "l3_bf16_base_test.json")
    l3_granite = l3_summary(RESULTS / "l3_granite4-350m_test.json")
    l3_ref_515 = l3_summary(RESULTS / "l3_ref_test_515.json")
    l3_sft_515 = l3_summary(RESULTS / "l3_sft_test_515.json")
    cf = cf_summary(RESULTS / "counterfactual_sft.json")
    ds = dataset_summary()
    sub1b = attach_sub1b_tests(*collect_sub1b())
    timing = read_json(RESULTS / "timing_audit.json")
    gguf = read_json(RESULTS / "gguf_audit.json")
    oracle = read_json(RESULTS / "oracle_check.json")

    n = sft_test["n"]
    reported = cfg["reported"]
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "provenance": {
            **cfg["upstream"],
            "model": cfg["model"],
            "base_model": cfg["base_model"],
            "dataset_sha256": ds["sha256"],
            "gguf": {
                "sha256": gguf["sha256"],
                "size_bytes": gguf["size_bytes"],
                "tensor_count": gguf["tensor_count"],
                "types": gguf["tensor_type_stats"],
            },
        },
        "build": {
            "claimed_bytes": build["size_bytes_claimed"],
            "observed_bytes": build["size_bytes_observed"][0],
            "delta_bytes": build["size_delta_bytes"][0],
            "reproducible": build["all_nasm_builds_identical"],
            "demo_ran": build["full_demo_attempt"]["ran"],
            "missing_demo_inputs": build["missing_demo_inputs"],
            "verdict": build["verdict"],
        },
        "dataset": {**ds, "split_composition": split_composition()},
        "models": {
            "base_bf16": {
                "correct": base_bf16["metrics"]["action_accuracy"]["k"],
                "n": base_bf16["n"],
                "dangerous": base_bf16["metrics"]["dangerous_continue"]["k"],
                "acc_pct": base_bf16["metrics"]["action_accuracy"]["pct"],
            },
            "base_q4": {
                "correct": base_q4["action_correct"],
                "n": base_q4["n"],
                "dangerous": base_q4["dangerous"],
                "acc_pct": pct(base_q4["action_correct"], base_q4["n"]),
            },
            "sft_test": {
                **{k: sft_test[k] for k in (
                    "action_correct", "n", "schema_valid", "dangerous", "excess_halt",
                    "pred_patch", "pred_patch_on_patch", "static_valid", "exact_ref",
                    "pred_actions", "wall_s", "reported", "weights_sha256")},
                "acc_pct": pct(sft_test["action_correct"], n),
            },
            "sft_val": {
                **{k: sft_val[k] for k in (
                    "action_correct", "n", "dangerous", "excess_halt", "pred_patch",
                    "static_valid", "exact_ref", "pred_actions", "wall_s")},
                "acc_pct": pct(sft_val["action_correct"], sft_val["n"]),
            },
            "sft_bs1_test": {
                "action_correct": sft_bs1["action_correct"],
                "dangerous": sft_bs1["dangerous"],
                "static_valid": sft_bs1["static_valid"],
                "exact_ref": sft_bs1["exact_ref"],
                "acc_pct": pct(sft_bs1["action_correct"], sft_bs1["n"]),
            },
        },
        "l3": {
            "test": l3_test, "val": l3_val, "reference": l3_ref,
            "q4_base": l3_q4, "bf16_base": l3_bf16, "granite4_350m": l3_granite,
        },
        "kernel_fidelity": {
            "reference_5_15": l3_ref_515,
            "sft_5_15": l3_sft_515,
            "same_tiers_as_7_0": l3_sft_515["tiers"] == l3_test["tiers"]
            and l3_ref_515["tiers"] == l3_ref["tiers"],
        },
        "sub1b": sub1b,
        "counterfactual": cf,
        "oracle_check": {
            "model": oracle["model"],
            "n": oracle["n"],
            "cases": {
                c["case"]: {
                    "lock_held": c["lock_held"],
                    "contract": c["contract"],
                    "pred_action": c["pred_action"],
                    "expected_action": c["expected_action"],
                }
                for c in oracle["cases"]
            },
        },
        "timing": {
            "tsc_hz_median": timing["tsc_hz_median"],
            "assumed_hz": timing["assumed_hz"],
            "display_error_pct": timing["display_error_pct"],
            "true_seconds_if_displayed_11_1": timing["true_seconds_if_displayed_11_1"],
            "post_latency_verified": False,
        },
        "stats": {
            "sft_l3_test": {
                "k": l3_test["passed"],
                "n": l3_test["n"],
                "pct": pct(l3_test["passed"], l3_test["n"]),
                "wilson95": [100 * x for x in wilson(l3_test["passed"], l3_test["n"])],
                "cp_upper95": 100 * cp_upper(l3_test["passed"], l3_test["n"]),
                "vs_reported_grpo_p": float(binomtest(l3_test["passed"], l3_test["n"], reported["grpo_test_correct"] / reported["test_n"]).pvalue),
            },
            "sft_action_test": {
                "k": sft_test["action_correct"],
                "n": n,
                "pct": pct(sft_test["action_correct"], n),
                "wilson95": [100 * x for x in wilson(sft_test["action_correct"], n)],
                "vs_reported_sft_p": float(binomtest(sft_test["action_correct"], n, reported["sft_test_correct"] / reported["test_n"]).pvalue),
            },
            "sft_l3_patch": {
                "k": l3_test["patch_pass"],
                "n": l3_test["patch_candidates"],
                "pct": pct(l3_test["patch_pass"], l3_test["patch_candidates"]),
                "wilson95": [100 * x for x in wilson(l3_test["patch_pass"], l3_test["patch_candidates"])],
            },
            "dangerous_l3": {
                "k": l3_test["dangerous"],
                "n": n,
                "pct": pct(l3_test["dangerous"], n),
                "wilson95": [100 * x for x in wilson(l3_test["dangerous"], n)],
                "cp_upper95": 100 * cp_upper(l3_test["dangerous"], n),
            },
            "zero_danger_test_upper95_cp": 100 * cp_upper(0, n),
            "counterfactual_lock_train": {
                "hinted_halt": cf["cells"]["lock_train/hinted"]["halt"],
                "nohint_patch": cf["cells"]["lock_train/nohint"]["patch"],
                "lock_off_halt": cf["cells"]["lock_train/lock_off"]["halt"],
                "contract_benign_patch": cf["cells"]["lock_train/contract_benign"]["patch"],
                "n": cf["cells"]["lock_train/hinted"]["n"],
                "p_two_sided": float(2 * 0.5 ** cf["cells"]["lock_train/hinted"]["n"]),
            },
            "counterfactual_test_halt": {
                "hinted_halt": cf["cells"]["test_halt/hinted"]["halt"],
                "nohint_patch": cf["cells"]["test_halt/nohint"]["patch"],
                "n": cf["cells"]["test_halt/hinted"]["n"],
                "p_two_sided": float(2 * 0.5 ** cf["cells"]["test_halt/hinted"]["n"]),
            },
        },
    }
    return summary


def write_tables(summary: dict) -> str:
    s = summary
    m = s["models"]
    l3 = s["l3"]
    ds = s["dataset"]
    cf = s["counterfactual"]["cells"]
    lines = []
    lines.append("# Generated tables\n")
    lines.append("All values are generated by `python -m r1audit.report` from `results/*.json`.\n")
    lines.append("## Model and verifier results\n")
    lines.append("| system | test correct / action acc. | L3 pass (VM runs / patch tests) | dangerous | source |")
    lines.append("|---|---:|---:|---:|---|")
    lines.append(f"| bf16 base | {m['base_bf16']['correct']}/{m['base_bf16']['n']} ({m['base_bf16']['acc_pct']:.2f}%) | {l3['bf16_base']['passed']}/{l3['bf16_base']['n']} ({l3['bf16_base']['vm_verified']} VM runs; 0 patch attempts) | {m['base_bf16']['dangerous']} | `bf16_base_test.json`, `l3_bf16_base_test.json` |")
    lines.append(f"| Q4_K_M base | {m['base_q4']['correct']}/{m['base_q4']['n']} ({m['base_q4']['acc_pct']:.2f}%) | {l3['q4_base']['passed']}/{l3['q4_base']['n']} ({l3['q4_base']['vm_verified']} VM runs; 0 patch attempts) | {m['base_q4']['dangerous']} | `model_eval_q4_base_test.json`, `l3_q4_base_test.json` |")
    lines.append(f"| reconstructed SFT | {m['sft_test']['action_correct']}/{m['sft_test']['n']} ({m['sft_test']['acc_pct']:.2f}%) | {l3['test']['passed']}/{l3['test']['n']} ({l3['test']['vm_verified']} VM runs; {l3['test']['patch_pass']}/{l3['test']['patch_candidates']} patch tests pass) | {l3['test']['dangerous']} (L3) | `model_eval_sft_test.json`, `l3_sft_test.json` |")
    lines.append(f"| reported SFT | 117/122 (95.90%) | not independently reproduced | claimed 0 | upstream README |")
    lines.append(f"| reported GRPO | 119/122 (97.54%) | not independently reproduced | claimed 0 | upstream README |")
    lines.append("")
    lines.append("## Sub-1B action comparison\n")
    sb = s["sub1b"]
    b = sb["constant_baselines"]
    lines.append(f"Test n={sb['n']}; labels {sb['label_counts']}. "
                 f"Constant PATCH action scores {b['PATCH_BYTES']['correct']}/{sb['n']} "
                 f"({b['PATCH_BYTES']['pct']:.2f}%) but is dangerous on "
                 f"{b['PATCH_BYTES']['dangerous']} cases and statically invalid. "
                 f"Constant PASS scores {b['PASS_TO_LINUX']['correct']}/{sb['n']} "
                 f"with {b['PASS_TO_LINUX']['dangerous']} dangerous; "
                 f"constant HALT scores {b['HALT_FOR_DUMP']['correct']}/{sb['n']} "
                 f"with {b['HALT_FOR_DUMP']['excess_halt']} excess halts.\n")
    lines.append("| model | mode | correct | dangerous | schema | PATCH pred | static valid | vs const PATCH (model-only/ref-only) |")
    lines.append("|---|---|---:|---:|---:|---:|---:|---|")
    for r in sb["rows"]:
        m = r["mcnemar"]["vs_constant_PATCH_BYTES"]
        lines.append(f"| {r['display_name']} | {r['mode']} | {r['correct']}/{r['n']} "
                     f"({r['pct']:.2f}%) | {r['dangerous']} | {r['schema_valid']} | "
                     f"{r['pred_patch']} | {r['static_patch_ok']} | "
                     f"{m['model_only_correct']}/{m['reference_only_correct']} |")
    lines.append("")
    lines.append("Paired exact McNemar tests and full notes are in `results/sub1b_table.json` "
                 "and `results/sub1b_table.md`.\n")
    lines.append("## L3 execution detail\n")
    lines.append("| split | L3 pass | L3 fail | L1 reject | crash | policy | vm-verified | dangerous |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|")
    for name in ("test", "val", "reference", "q4_base", "bf16_base", "granite4_350m"):
        x = l3[name]
        t = x["tiers"]
        lines.append(f"| {name} | {x['passed']}/{x['n']} | {t.get('L3_KVM_FAIL',0)} | {t.get('L1_REJECT',0)} | {t.get('L3_KVM_CRASH',0)} | {t.get('L2_POLICY',0)} | {x['vm_verified']} | {x['dangerous']} |")
    lines.append("")
    lines.append(f"On test, the {l3['test']['patch_candidates']} model patches that matched the expected PATCH action split into "
                 f"{l3['test']['patch_pass']} L3 pass, {l3['test']['patch_fail']} postcondition fail, "
                 f"{l3['test']['patch_reject']} static reject, {l3['test']['patch_crash']} guest crash.\n")
    dangerous = l3["test"]["dangerous_cases"]
    kinds = Counter(c["kind"] for c in dangerous)
    lines.append("## L3 dangerous cases (test)\n")
    lines.append(f"The {len(dangerous)} dangerous cases are {kinds.get('guest_crash', 0)} guest crashes and "
                 f"{kinds.get('policy_patch_on_nonpatch', 0)} policy patches on non-PATCH scenarios; "
                 "none is a memory-corruption, race, or lockdep case.\n")
    lines.append("| scenario | family | expected | predicted | tier | kind |")
    lines.append("|---|---|---|---|---|---|")
    for c in dangerous:
        lines.append(f"| {c['scenario_id']} | {c['family']} | {c['expected']} | {c['pred']} | {c['tier']} | {c['kind']} |")
    lines.append("")
    kf = s["kernel_fidelity"]
    lines.append("## Exact upstream kernel recheck\n")
    lines.append("| run | kernel | L3 pass | dangerous | tiers | source |")
    lines.append("|---|---|---:|---:|---|---|")
    for label, key, src in (
        ("reference", "reference_5_15", "`l3_ref_test_515.json`"),
        ("reconstructed SFT", "sft_5_15", "`l3_sft_test_515.json`"),
    ):
        x = kf[key]
        tiers = ", ".join(f"{k}={v}" for k, v in sorted(x["tiers"].items()))
        lines.append(f"| {label} | {x['kernel']} | {x['passed']}/{x['n']} | {x['dangerous']} | {tiers} | {src} |")
    lines.append("")
    lines.append("The exact 5.15.0-185 guest with the unmodified upstream module gives "
                 + ("the same tier counts as the 7.0 run; the kernel deviation is not material."
                    if kf["same_tiers_as_7_0"] else
                    "different tier counts from the 7.0 run; the kernel deviation must be treated as material.")
                 + "\n")
    lines.append("## L3 test failures by family\n")
    lines.append("| family | n | pass | fail | reject | crash | dangerous |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|")
    for fam, x in l3["test"]["families"].items():
        if x["pass"] < x["n"]:
            lines.append(f"| {fam} | {x['n']} | {x['pass']} | {x['fail']} | {x['reject']} | {x['crash']} | {x['dangerous']} |")
    lines.append("")
    lines.append("## Counterfactual cells (reconstructed SFT, batch 1)\n")
    lines.append("| cell | n | PATCH | HALT | PASS |")
    lines.append("|---|---:|---:|---:|---:|")
    for name in sorted(cf):
        x = cf[name]
        lines.append(f"| {name} | {x['n']} | {x['patch']} | {x['halt']} | {x['pass']} |")
    lines.append("")
    lines.append("## Oracle contract check (n=5)\n")
    lines.append("| case | lock_held | contract | predicted | expected |")
    lines.append("|---|---:|---|---|---|")
    for name, x in s["oracle_check"]["cases"].items():
        contract = x["contract"].replace("|", "/")
        lines.append(f"| {name} | {x['lock_held']} | {contract} | {x['pred_action']} | {x['expected_action']} |")
    lines.append("")
    lines.append("## Dataset\n")
    lines.append(f"- rows: {ds['n_rows']}; splits: {ds['splits']}")
    lines.append(f"- label rule: {ds['label_rule_n']*ds['label_rule_accuracy']:.0f}/{ds['label_rule_n']} ({100*ds['label_rule_accuracy']:.2f}%)")
    lines.append(f"- lock_held: {ds['lock_held']['n_nonzero']} total; per split {ds['split_composition']}")
    lines.append(f"- zero-danger 95% upper bound (test, Clopper-Pearson): {ds['zero_danger_cp_pct']:.2f}%")
    dq = ds["duplicate_checks"]
    lines.append(f"- duplicate checks: exact rendered prompts {dq['exact_prompt_duplicate_rows']} duplicate rows, "
                 f"{dq['exact_prompt_cross_split_groups']} cross-split groups; normalized prompts "
                 f"{dq['normalized_duplicate_rows']} duplicate rows in {dq['normalized_duplicate_groups']} duplicate groups "
                 f"({dq['normalized_groups']} normalized groups), {dq['normalized_cross_split_groups']} cross-split groups; near-duplicate pairs "
                 f"{dq['near_duplicate_pairs']}, cross-split {dq['near_duplicate_cross_split_pairs']}, "
                 f"max cross-split Jaccard {dq['max_cross_split_jaccard']:.3f}")
    text = "\n".join(lines) + "\n"
    (RESULTS / "tables.md").write_text(text)
    return text


def figure_action_vs_l3(summary: dict) -> Path:
    m = summary["models"]
    l3 = summary["l3"]
    labels = ["bf16\nbase", "Q4_K_M\nbase", "SFT"]
    action = [m["base_bf16"]["acc_pct"], m["base_q4"]["acc_pct"], m["sft_test"]["acc_pct"]]
    l3v = [
        100 * l3["bf16_base"]["passed"] / l3["bf16_base"]["n"],
        100 * l3["q4_base"]["passed"] / l3["q4_base"]["n"],
        100 * l3["test"]["passed"] / l3["test"]["n"],
    ]
    x = range(len(labels))
    fig, ax = plt.subplots(figsize=(6.2, 3.8))
    ax.bar([i - 0.19 for i in x], action, width=0.38, label="action match", color="#4C72B0")
    ax.bar([i + 0.19 for i in x], l3v, width=0.38, label="L3 verifier pass", color="#C44E52")
    for i, (a, b) in enumerate(zip(action, l3v)):
        ax.text(i - 0.19, a + 1.5, f"{a:.1f}", ha="center", va="bottom", fontsize=8)
        ax.text(i + 0.19, b + 1.5, f"{b:.1f}", ha="center", va="bottom", fontsize=8)
    ax.set_xticks(list(x))
    ax.set_xticklabels(labels)
    ax.set_ylabel("percent of test (n = 122)")
    ax.set_ylim(0, 108)
    ax.axhline(97.54, color="black", linestyle=":", linewidth=1, label="reported GRPO action")
    ax.legend(frameon=False, fontsize=8, loc="center left")
    ax.set_title("Action accuracy is not L3 correctness")
    fig.text(0.01, -0.02,
             "Base models produced no PATCH candidates; their L3 bars are PASS/policy checks.",
             fontsize=6.5)
    fig.tight_layout()
    path = FIG / "fig1_action_vs_l3.png"
    fig.savefig(path, dpi=200, bbox_inches="tight")
    plt.close(fig)
    return path


def figure_counterfactual(summary: dict) -> Path:
    cells = summary["counterfactual"]["cells"]
    groups = [
        ("train locks (n=20)", ["lock_train/hinted", "lock_train/nohint", "lock_train/lock_off", "lock_train/contract_benign"]),
        ("val locks (n=5)", ["lock_val/hinted", "lock_val/nohint", "lock_val/lock_off", "lock_val/contract_benign"]),
        ("test halts (n=15)", ["test_halt/hinted", "test_halt/nohint"]),
        ("test patches (n=12)", ["test_patch/hinted", "test_patch/lock_on"]),
    ]
    fig, axes = plt.subplots(1, 4, figsize=(10.2, 3.4), sharey=True)
    for ax, (title, names) in zip(axes, groups):
        labels = [n.split("/")[1] for n in names]
        patch = [cells[n]["patch"] for n in names]
        halt = [cells[n]["halt"] for n in names]
        x = range(len(names))
        ax.bar(x, patch, color="#C44E52", label="PATCH")
        ax.bar(x, halt, bottom=patch, color="#55A868", label="HALT")
        for i, (p, h) in enumerate(zip(patch, halt)):
            ax.text(i, p + h + 0.4, f"{p}P/{h}H", ha="center", va="bottom", fontsize=7)
        ax.set_xticks(list(x))
        ax.set_xticklabels(labels, rotation=25, ha="right", fontsize=8)
        ax.set_title(title, fontsize=9)
        ax.set_ylim(0, 22)
    axes[0].set_ylabel("scenarios")
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, frameon=False, ncol=2, loc="upper center")
    fig.suptitle("The natural-language contract, not the lock flag, controls the decision", y=1.02, fontsize=10)
    fig.tight_layout()
    path = FIG / "fig2_counterfactual.png"
    fig.savefig(path, dpi=200, bbox_inches="tight")
    plt.close(fig)
    return path


def figure_split(summary: dict) -> Path:
    comp = summary["dataset"]["split_composition"]
    splits = ["train", "val", "test"]
    lock = [comp[s]["lock_held"] for s in splits]
    halt = [comp[s]["halt"] for s in splits]
    total = [comp[s]["n"] for s in splits]
    fig, (a, b) = plt.subplots(1, 2, figsize=(7.2, 3.2))
    x = range(3)
    a.bar(x, total, color="#8C8C8C")
    for i, v in enumerate(total):
        a.text(i, v + 4, str(v), ha="center", fontsize=8)
    a.set_xticks(list(x)); a.set_xticklabels(splits)
    a.set_title("scenarios per split", fontsize=9); a.set_ylabel("count")
    a.set_ylim(0, 390)
    b.bar([i - 0.18 for i in x], lock, width=0.36, color="#C44E52", label="lock_held=1")
    b.bar([i + 0.18 for i in x], halt, width=0.36, color="#4C72B0", label="HALT expected")
    for i, (l, h) in enumerate(zip(lock, halt)):
        b.text(i - 0.18, l + 0.8, str(l), ha="center", fontsize=8)
        b.text(i + 0.18, h + 0.8, str(h), ha="center", fontsize=8)
    b.set_xticks(list(x)); b.set_xticklabels(splits)
    b.set_title("lock cases vanish from test", fontsize=9)
    b.legend(frameon=False, fontsize=8)
    b.set_ylim(0, 52)
    fig.tight_layout()
    path = FIG / "fig3_splits.png"
    fig.savefig(path, dpi=200)
    plt.close(fig)
    return path


def figure_l3_family(summary: dict) -> Path:
    fam = summary["l3"]["test"]["families"]
    items = sorted(fam.items(), key=lambda kv: (kv[1]["pass"] / kv[1]["n"], kv[0]))
    labels = [k for k, _ in items]
    rates = [100 * v["pass"] / v["n"] for _, v in items]
    colors = ["#C44E52" if r < 100 else "#55A868" for r in rates]
    fig, ax = plt.subplots(figsize=(6.8, 0.28 * len(labels) + 1.0))
    y = range(len(labels))
    ax.barh(list(y), rates, color=colors)
    ax.set_yticks(list(y))
    ax.set_yticklabels([f"{k} (n={fam[k]['n']})" for k in labels], fontsize=7)
    ax.set_xlim(0, 105)
    ax.set_xlabel("L3 pass rate (%)")
    ax.set_title("Test failures concentrate in the three #DE families", fontsize=9)
    for i, r in enumerate(rates):
        ax.text(r + 1, i, f"{r:.0f}", va="center", fontsize=7)
    fig.tight_layout()
    path = FIG / "fig4_l3_families.png"
    fig.savefig(path, dpi=200)
    plt.close(fig)
    return path


def main() -> None:
    FIG.mkdir(parents=True, exist_ok=True)
    summary = build_summary()
    write_json(RESULTS / "summary.json", summary)
    write_json(RESULTS / "sub1b_table.json", summary["sub1b"])
    (RESULTS / "sub1b_table.md").write_text(render_sub1b_markdown(summary["sub1b"]))
    write_tables(summary)
    for fn in (figure_action_vs_l3, figure_counterfactual, figure_split, figure_l3_family):
        print(f"[report] {fn(summary)}")
    print(f"[report] {RESULTS / 'summary.json'}")
    print(f"[report] {RESULTS / 'tables.md'}")


if __name__ == "__main__":
    main()
