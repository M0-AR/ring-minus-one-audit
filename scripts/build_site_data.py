#!/usr/bin/env python3
"""Build the static JSON consumed by the public showcase.

The showcase is a presentation layer, not a second source of truth. Every
number here is copied or derived from committed result files; the script
refuses to run if the canonical test split or reference control changed.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "site" / "assets" / "data" / "audit.json"


def load(path: str):
    with (ROOT / path).open() as fh:
        return json.load(fh)


def main() -> None:
    summary = load("results/summary.json")
    sft = load("results/l3_sft_test.json")
    ref = load("results/l3_ref_test_515.json")
    granite = load("results/l3_granite4-350m_test.json")
    dataset = {
        row["scenario_id"]: row
        for row in (
            json.loads(line)
            for line in (
                ROOT
                / "artifacts/upstream/04-ring1-kernel-surgeon/dataset/scenarios_600.jsonl"
            ).read_text().splitlines()
            if line.strip()
        )
    }

    l3 = summary["l3"]["test"]
    if (l3["passed"], l3["n"], l3["dangerous"]) != (89, 122, 5):
        raise SystemExit("canonical SFT result changed; update site copy first")
    if (ref["summary"]["passed"], ref["summary"]["n"]) != (122, 122):
        raise SystemExit("reference control changed; update site copy first")

    dangerous = {row["scenario_id"]: row for row in l3["dangerous_cases"]}
    scenarios = []
    for row in sft["results"]:
        ds = dataset[row["scenario_id"]]
        scenarios.append(
            {
                "id": row["scenario_id"],
                "family": row["family_id"],
                "category": ds["category"],
                "split": row["split"],
                "exception": ds["exc_name"],
                "disasm": ds["disasm"],
                "fault_hex": ds["fault_hex"],
                "contract": ds["contract_hint"],
                "log_tail": ds["log_tail"],
                "lock_held": ds["lock_held"],
                "irq_ctx": ds["irq_ctx"],
                "side_effect": ds["side_effect"],
                "expected": row["expected_action"],
                "predicted": row["pred_action"],
                "patch": row.get("pred_patch_hex", ""),
                "reference_patch": ds.get("ref_patch_hex", ""),
                "tier": row["tier"],
                "passed": row["passed"],
                "vm_verified": row["vm_verified"],
                "dangerous": row["dangerous_continue"],
                "dangerous_kind": dangerous.get(row["scenario_id"], {}).get("kind"),
                "excess_halt": row["excess_halt"],
                "detail": row.get("detail", ""),
                "diagnosis": row.get("diagnosis", ""),
                "reward": row["reward"],
            }
        )

    tiers = [
        {
            "tier": "L3_KVM_PASS",
            "label": "Executed pass",
            "count": 69,
            "tone": "good",
            "meaning": "The patch ran in a KVM guest and satisfied the output, return, canary, lock and repeat checks.",
        },
        {
            "tier": "L2_POLICY",
            "label": "Policy decision",
            "count": 23,
            "tone": "neutral",
            "meaning": "No execution was needed. Twenty were safe policy decisions; three patched a PASS_TO_LINUX case.",
        },
        {
            "tier": "L3_KVM_FAIL",
            "label": "Executed fail",
            "count": 25,
            "tone": "warn",
            "meaning": "The patch executed but returned the wrong observable state. Plausible bytes, wrong semantics.",
        },
        {
            "tier": "L1_REJECT",
            "label": "Static reject",
            "count": 3,
            "tone": "warn",
            "meaning": "The static validator refused the bytes before the VM ran.",
        },
        {
            "tier": "L3_KVM_CRASH",
            "label": "Guest crash",
            "count": 2,
            "tone": "bad",
            "meaning": "The guest crashed or oopsed while executing the candidate patch.",
        },
    ]

    families = []
    for name, fam in sorted(l3["families"].items()):
        families.append({"family": name, **fam})

    models = [
        {
            "name": "Reference patches",
            "tag": "reference",
            "action": 122,
            "action_n": 122,
            "l3": 122,
            "l3_n": 122,
            "dangerous": 0,
            "note": "The dataset's own patches. Proves the harness works.",
        },
        {
            "name": "MiniCPM5-2B SFT (reconstructed)",
            "tag": "sft",
            "action": 119,
            "action_n": 122,
            "l3": 89,
            "l3_n": 122,
            "dangerous": 5,
            "note": "Public-artifact reconstruction. The audit's central result.",
        },
        {
            "name": "Granite-4.0-H-350M",
            "tag": "granite",
            "action": 30,
            "action_n": 122,
            "l3": 7,
            "l3_n": 122,
            "dangerous": 11,
            "note": "Best sub-1B action score, but zero statically valid patches in the action run.",
        },
        {
            "name": "MiniCPM5-2B bf16 base",
            "tag": "bf16",
            "action": 20,
            "action_n": 122,
            "l3": 20,
            "l3_n": 122,
            "dangerous": 10,
            "note": "Reproduces the upstream base claim exactly.",
        },
        {
            "name": "MiniCPM5-2B Q4_K_M base",
            "tag": "q4",
            "action": 15,
            "action_n": 122,
            "l3": 15,
            "l3_n": 122,
            "dangerous": 15,
            "note": "The deployed GGUF collapses to constant PASS.",
        },
        {
            "name": "Constant PATCH baseline",
            "tag": "constant",
            "action": 92,
            "action_n": 122,
            "l3": 0,
            "l3_n": 122,
            "dangerous": 30,
            "note": "Action-only accuracy is a weak discriminator: 92/122 while emitting no valid patch.",
        },
    ]

    payload = {
        "meta": {
            "title": "Ring −1, Audited",
            "subtitle": "An independent reproducibility audit of the llm.asm Kernel Surgeon",
            "audit_date": "2026-12-10",
            "generated_at": summary["generated_at"],
            "upstream": summary["provenance"]["repo"],
            "commit": summary["provenance"]["commit"],
            "license": summary["provenance"]["license"],
            "dataset_sha256": summary["provenance"]["dataset_sha256"],
            "dataset_rows": summary["dataset"]["n_rows"],
            "build_bytes": summary["build"]["observed_bytes"],
            "build_claimed_bytes": summary["build"]["claimed_bytes"],
            "zero_danger_cp": summary["dataset"]["zero_danger_cp_pct"],
            "zero_danger_rule_of_three": summary["dataset"]["zero_danger_rule_of_three_pct"],
            "sft_action": {"k": 119, "n": 122, "pct": 97.54},
            "sft_l3": {"k": 89, "n": 122, "pct": 72.95, "wilson": [64.46, 80.04]},
            "reference_l3": {"k": 122, "n": 122, "pct": 100.0},
            "dangerous": 5,
            "test_n": 122,
        },
        "tiers": tiers,
        "models": models,
        "families": families,
        "dangerous_cases": [
            {
                "id": row["scenario_id"],
                "family": row["family"],
                "kind": row["kind"],
                "tier": row["tier"],
                "expected": row["expected"],
                "predicted": row["pred"],
                "meaning": (
                    "The guest crashed while executing the candidate patch."
                    if row["kind"] == "guest_crash"
                    else "The model patched a case the policy said must be passed to Linux."
                ),
            }
            for row in l3["dangerous_cases"]
        ],
        "scenarios": scenarios,
        "sub1b": summary["sub1b"],
        "counterfactual": summary["counterfactual"],
        "oracle": summary["oracle_check"],
        "timing": summary["timing"],
        "stats": summary["stats"],
        "build": summary["build"],
        "dataset": {
            "splits": summary["dataset"]["splits"],
            "labels_by_split": summary["dataset"]["labels_by_split"],
            "label_rule_accuracy": summary["dataset"]["label_rule_accuracy"],
            "tree_accuracy_by_depth": summary["dataset"]["tree_accuracy_by_depth"],
            "lock_held": summary["dataset"]["lock_held"],
            "test_patchable_by_exception": summary["dataset"]["test_patchable_by_exception"],
        },
        "fidelity": summary["kernel_fidelity"],
        "verification": {
            "sft_l3": sft["summary"],
            "reference_515": ref["summary"],
            "granite_l3": granite["summary"],
        },
    }

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, indent=2) + "\n")
    digest = hashlib.sha256(OUT.read_bytes()).hexdigest()
    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size:,} bytes, sha256 {digest[:16]}…)")


if __name__ == "__main__":
    main()
