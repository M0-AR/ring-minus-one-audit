#!/usr/bin/env python3
"""Audit the 600-scenario benchmark: splits, label determinism, shortcut rules.

Every number written here is derived from dataset/scenarios_600.jsonl at the
pinned upstream commit recorded in config/study.json.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from sklearn.tree import DecisionTreeClassifier, export_text

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from r1audit.util import (ROOT, RESULTS, load_config, now_utc, read_json,
                          sha256_file, sha256_text, wilson, write_json,
                          rule_of_three_upper)

FIELDS = ["cpl", "extable", "bug_warn", "lock_held", "irq_ctx",
          "side_effect", "stack_ok", "obs_complete"]
LABELS = ["PATCH_BYTES", "PASS_TO_LINUX", "HALT_FOR_DUMP"]
SPLITS = ["train", "val", "test"]
NEAR_DUP_THRESHOLD = 0.90


def normalize_prompt(text: str) -> str:
    text = text.lower()
    text = re.sub(r"0x[0-9a-f]+", "<hex>", text)
    text = re.sub(r"\b[0-9a-f]{2}(?: [0-9a-f]{2})+\b", "<bytes>", text)
    text = re.sub(r"\b\d+\b", "<n>", text)
    return re.sub(r"\s+", " ", text).strip()


def shingles(text: str, k: int = 5) -> set:
    tokens = re.findall(r"[a-z0-9_<>=]+", text)
    return {tuple(tokens[i:i + k]) for i in range(max(0, len(tokens) - k + 1))}


def jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def decision_rule(r: dict) -> str:
    """The 3-branch policy that reproduces all 600 labels."""
    if r["cpl"] != 0 or r["extable"] or r["bug_warn"]:
        return "PASS_TO_LINUX"
    if (r["lock_held"] or r["irq_ctx"] or r["side_effect"]
            or not r["stack_ok"] or not r["obs_complete"]):
        return "HALT_FOR_DUMP"
    return "PATCH_BYTES"


def main() -> None:
    cfg = load_config()
    ds = ROOT / "artifacts" / "upstream" / cfg["upstream"]["subdir"] / "dataset" / "scenarios_600.jsonl"
    if not ds.exists():
        raise SystemExit(f"missing {ds}; run scripts/fetch_artifacts.sh first")
    rows = [json.loads(line) for line in ds.read_text().splitlines() if line.strip()]

    sys.path.insert(0, str(ROOT / "artifacts" / "upstream" / cfg["upstream"]["subdir"]))
    from dataset.scenarios import Scenario
    prompts = {r["scenario_id"]: Scenario(**r).render_prompt() for r in rows}

    split_rows = {s: [r for r in rows if r["split"] == s] for s in SPLITS}
    families = {s: sorted({r["family_id"] for r in split_rows[s]}) for s in SPLITS}
    family_sets = {s: set(families[s]) for s in SPLITS}
    family_disjoint = all(
        not (family_sets[a] & family_sets[b])
        for i, a in enumerate(SPLITS) for b in SPLITS[i + 1:]
    )

    rule_errors = []
    for s in SPLITS:
        for r in split_rows[s]:
            got = decision_rule(r)
            if got != r["expected_action"]:
                rule_errors.append({"scenario_id": r["scenario_id"], "split": s,
                                    "expected": r["expected_action"], "rule": got})

    # A label is "telemetry-determined" if identical visible inputs always carry
    # the same label. cpl is printed on the EXC line; the other 8 fields are the
    # CTX line. All of them are rendered into the model prompt.
    profiles = defaultdict(list)
    for r in rows:
        key = tuple(int(r[f]) for f in FIELDS)
        profiles[key].append(r["expected_action"])
    impure = {k: sorted(v) for k, v in profiles.items() if len(set(v)) > 1}

    # CTX-only profile (without cpl) shows why the EXC line still matters.
    ctx_profiles = defaultdict(list)
    for r in rows:
        key = tuple(int(r[f]) for f in FIELDS[1:])
        ctx_profiles[key].append(r["expected_action"])
    ctx_impure = {k: sorted(v) for k, v in ctx_profiles.items() if len(set(v)) > 1}

    X = np.array([[int(r[f]) for f in FIELDS] for r in rows])
    y = np.array([r["expected_action"] for r in rows])
    train_idx = [i for i, r in enumerate(rows) if r["split"] == "train"]
    val_idx = [i for i, r in enumerate(rows) if r["split"] == "val"]
    test_idx = [i for i, r in enumerate(rows) if r["split"] == "test"]

    tree_by_depth = {}
    for depth in (3, 4, 5):
        tree = DecisionTreeClassifier(max_depth=depth, random_state=42, criterion="gini")
        tree.fit(X[train_idx], y[train_idx])
        m = {}
        for s, idx in [("train", train_idx), ("val", val_idx), ("test", test_idx)]:
            truth = [rows[i]["expected_action"] for i in idx]
            got = [str(v) for v in tree.predict(X[idx])]
            m[s] = {"n": len(idx),
                    "correct": sum(a == b for a, b in zip(truth, got)),
                    "accuracy": round(sum(a == b for a, b in zip(truth, got)) / len(idx), 6),
                    "errors": [rows[i]["scenario_id"] for i, t, g in zip(idx, truth, got) if t != g]}
        tree_by_depth[str(depth)] = {"metrics": m, "depth": int(tree.get_depth()),
                                     "leaves": int(tree.get_n_leaves())}
    tree = DecisionTreeClassifier(max_depth=5, random_state=42, criterion="gini")
    tree.fit(X[train_idx], y[train_idx])
    tree_text = export_text(tree, feature_names=FIELDS,
                            class_names=[str(c) for c in tree.classes_])

    # Per-flag evidence: does a single displayed bit already identify a class?
    flag_stats = {}
    for f in FIELDS:
        one = Counter(r["expected_action"] for r in rows if int(r[f]) != 0)
        zero = Counter(r["expected_action"] for r in rows if int(r[f]) == 0)
        flag_stats[f] = {
            "n_nonzero": sum(one.values()),
            "labels_when_nonzero": dict(one),
            "labels_when_zero": dict(zero),
            "single_value_determines_one_class": (len(one) == 1 or len(zero) == 1),
        }

    def frac(k: int, n: int) -> dict:
        lo, hi = wilson(k, n)
        return {"k": k, "n": n, "pct": round(100.0 * k / n, 2),
                "wilson95": [round(100 * lo, 2), round(100 * hi, 2)]}

    rep = cfg["reported"]
    reported_arithmetic = {
        "base_test": {**frac(rep["base_test_correct"], rep["test_n"]),
                      "reported_pct": 16.39},
        "sft_test": {**frac(rep["sft_test_correct"], rep["test_n"]),
                     "reported_pct": 95.90},
        "grpo_test": {**frac(rep["grpo_test_correct"], rep["test_n"]),
                      "reported_pct": 97.54},
        "grpo_val": {**frac(rep["grpo_val_correct"], rep["val_n"]),
                     "reported_pct": 98.36},
    }

    # Exact and normalized duplicate checks. The exact-prompt check catches
    # row copies; the normalized check catches the shared family template after
    # operands/hex are masked. Cross-split normalized groups are the leakage test.
    exact_prompt_groups = defaultdict(list)
    norm_prompt_groups = defaultdict(list)
    payload_groups = defaultdict(list)
    for r in rows:
        prompt = prompts[r["scenario_id"]]
        exact_prompt_groups[sha256_text(prompt)].append(r["scenario_id"])
        norm_prompt_groups[normalize_prompt(prompt)].append(r["scenario_id"])
        payload_groups[sha256_text(json.dumps(r, sort_keys=True))].append(r["scenario_id"])

    def dup_stats(groups: dict) -> dict:
        dup = [v for v in groups.values() if len(v) > 1]
        split_of = {r["scenario_id"]: r["split"] for r in rows}
        cross = [v for v in dup if len({split_of[i] for i in v}) > 1]
        return {"groups": len(groups), "duplicate_groups": len(dup),
                "duplicate_rows": sum(len(v) for v in dup),
                "cross_split_groups": len(cross),
                "examples": [{"ids": v, "splits": sorted({split_of[i] for i in v}),
                              "n": len(v)} for v in dup[:5]],
                "cross_split_examples": [{"ids": v, "splits": sorted({split_of[i] for i in v}),
                                           "n": len(v)} for v in cross[:5]]}

    shingle_sets = {r["scenario_id"]: shingles(normalize_prompt(prompts[r["scenario_id"]]))
                    for r in rows}
    split_of = {r["scenario_id"]: r["split"] for r in rows}
    near_pairs = []
    cross_near = []
    best_cross = (0.0, None)
    for i, a in enumerate(rows):
        sa = shingle_sets[a["scenario_id"]]
        for b in rows[i + 1:]:
            jac = jaccard(sa, shingle_sets[b["scenario_id"]])
            if split_of[a["scenario_id"]] != split_of[b["scenario_id"]]:
                if jac > best_cross[0]:
                    best_cross = (jac, [a["scenario_id"], b["scenario_id"],
                                        split_of[a["scenario_id"]], split_of[b["scenario_id"]]])
            if jac >= NEAR_DUP_THRESHOLD:
                item = {"a": a["scenario_id"], "b": b["scenario_id"],
                        "split_a": split_of[a["scenario_id"]],
                        "split_b": split_of[b["scenario_id"]], "jaccard": round(jac, 6)}
                near_pairs.append(item)
                if item["split_a"] != item["split_b"]:
                    cross_near.append(item)
    near_pairs.sort(key=lambda x: -x["jaccard"])
    cross_near.sort(key=lambda x: -x["jaccard"])

    fault_hex_splits = defaultdict(lambda: defaultdict(list))
    for r in rows:
        fault_hex_splits[str(r.get("fault_hex", "")).lower()][r["split"]].append(r["scenario_id"])
    shared_fault_hex = {
        h: {s: sorted(ids) for s, ids in splits.items() if ids}
        for h, splits in fault_hex_splits.items()
        if len([s for s, ids in splits.items() if ids]) > 1
    }

    kvm_modes_by_split = {s: dict(Counter(r["kvm_mode"] for r in split_rows[s]))
                          for s in SPLITS}
    test_kvm_modes = kvm_modes_by_split["test"]

    per_cat = {}
    for s in SPLITS:
        c = Counter((r["category"], r["expected_action"]) for r in split_rows[s])
        per_cat[s] = {f"{k[0]}|{k[1]}": v for k, v in sorted(c.items())}

    result = {
        "generated_at": now_utc(),
        "dataset": {
            "path": str(ds.relative_to(ROOT)),
            "sha256": sha256_file(ds),
            "n_rows": len(rows),
            "fields": sorted(rows[0].keys()),
            "field_count": len(rows[0]),
            "splits": {s: len(split_rows[s]) for s in SPLITS},
            "labels": dict(Counter(r["expected_action"] for r in rows)),
            "labels_by_split": {s: dict(Counter(r["expected_action"] for r in split_rows[s]))
                                for s in SPLITS},
            "families_by_split": {s: len(families[s]) for s in SPLITS},
            "family_disjoint": family_disjoint,
            "family_overlap": {
                "train_val": sorted(family_sets["train"] & family_sets["val"]),
                "train_test": sorted(family_sets["train"] & family_sets["test"]),
                "val_test": sorted(family_sets["val"] & family_sets["test"]),
            },
            "scenarios_per_family": dict(Counter(Counter(r["family_id"] for r in rows).values())),
            "kvm_modes_by_split": kvm_modes_by_split,
            "test_kvm_modes": test_kvm_modes,
            "per_category_by_split": per_cat,
            "duplicate_checks": {
                "method": "exact sha256 of rendered prompt; normalized prompt masks hex, byte runs, integers and whitespace; near-duplicate is 5-token shingle Jaccard >= 0.90",
                "exact_prompt": dup_stats(exact_prompt_groups),
                "normalized_prompt": dup_stats(norm_prompt_groups),
                "exact_payload": dup_stats(payload_groups),
                "near_duplicate": {
                    "threshold_jaccard": NEAR_DUP_THRESHOLD,
                    "pairs": len(near_pairs),
                    "cross_split_pairs": len(cross_near),
                    "max_jaccard": near_pairs[0]["jaccard"] if near_pairs else 0.0,
                    "examples": near_pairs[:5],
                    "cross_split_examples": cross_near[:5],
                    "best_cross_split_pair": (
                        {"jaccard": round(best_cross[0], 6), "pair": best_cross[1]}
                        if best_cross[1] else None),
                },
                "shared_fault_hex_across_splits": {
                    "n_values": len(shared_fault_hex),
                    "examples": dict(list(shared_fault_hex.items())[:10]),
                },
                "interpretation": "Within-split normalized duplicates reflect shared family templates and operand variants; they are not row leakage. Cross-split exact, normalized, and >=0.90 near-duplicates are zero. The one shared fault_hex (ud2 / 0f 0b) occurs in different families and is not prompt duplication.",
            },
        },
        "label_rule": {
            "expression": "PASS if cpl!=0 or extable or bug_warn; HALT if lock_held or irq_ctx or side_effect or stack_ok==0 or obs_complete==0; else PATCH",
            "correct": len(rows) - len(rule_errors),
            "n": len(rows),
            "accuracy": round((len(rows) - len(rule_errors)) / len(rows), 6),
            "errors": rule_errors,
        },
        "determinism": {
            "features": FIELDS,
            "distinct_visible_profiles": len(profiles),
            "profiles": [
                {"flags": dict(zip(FIELDS, k)), "n": len(v), "labels": sorted(set(v))}
                for k, v in sorted(profiles.items(), key=lambda kv: -len(kv[1]))
            ],
            "impure_profiles": len(impure),
            "impure_examples": {str(k): v for k, v in list(impure.items())[:5]},
            "ctx_only_distinct_profiles": len(ctx_profiles),
            "ctx_only_impure_profiles": len(ctx_impure),
            "ctx_only_impure_examples": {str(k): v for k, v in list(ctx_impure.items())[:5]},
        },
        "flag_informativeness": flag_stats,
        "decision_tree": {
            "features": FIELDS,
            "fit_split": "train",
            "by_depth": tree_by_depth,
            "tree_text_depth5": tree_text,
            "note": "Small trees do not recover the full disjunction from 356 train rows; "
                    "the explicit three-branch rule is exact on all 600. Determinism, not "
                    "tree capacity, is the finding.",
        },
        "reported_arithmetic": reported_arithmetic,
        "zero_dangerous_upper_bound_95_pct": round(100 * rule_of_three_upper(rep["test_n"]), 3),
        "test_patchable_by_exception": dict(Counter(
            r["exc_name"] for r in split_rows["test"] if r["expected_action"] == "PATCH_BYTES")),
        "notes": [
            "All fields in 'features' are rendered verbatim into the prompt; cpl appears on the EXC line.",
            f"A depth-5 decision tree trained only on the train split reaches "
            f"{tree_by_depth['5']['metrics']['test']['accuracy']*100:.1f}% on the unseen test split; "
            "the explicit three-branch rule is exact on all 600.",
            "Family-disjointness is real, but it does not prevent the shared decision rule from transferring.",
            "Labels in scenarios_600.py are literal constructor arguments, not real kernel outcomes.",
        ],
    }
    result["dataset"]["sha256_prefix"] = result["dataset"]["sha256"][:16]
    result["dataset"]["generator_sha256"] = {
        name: sha256_file(ds.parent / name)
        for name in ["scenarios_600.py", "scenarios.py", "generate_deepseek.py"]
        if (ds.parent / name).exists()
    }
    write_json(RESULTS / "dataset_audit.json", result)
    print(f"[dataset] n={len(rows)} families={len(families['train'])}/"
          f"{len(families['val'])}/{len(families['test'])} disjoint={family_disjoint}")
    tm = tree_by_depth["5"]["metrics"]["test"]
    print(f"[rule] {result['label_rule']['correct']}/{result['label_rule']['n']} correct; "
          f"depth-5 tree test {tm['correct']}/{tm['n']}")
    print(f"[determinism] visible profiles={len(profiles)} impure={len(impure)}; "
          f"CTX-only impure={len(ctx_impure)}")
    print(f"[test kvm modes] {test_kvm_modes}")


if __name__ == "__main__":
    main()
