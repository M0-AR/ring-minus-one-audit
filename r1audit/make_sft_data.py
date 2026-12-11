#!/usr/bin/env python3
"""Reconstruct the missing SFT split from published labels and reference patches.

The upstream `runs/latest_dataset_600/sft_{train,val,test}.jsonl` files (teacher
outputs from a DeepSeek API pass) are not in the repository. This script builds
an equivalent supervised dataset from fields that are published:

  * messages use the deployed short system prompt and Scenario.render_prompt();
  * the assistant target is the exact 3-line contract;
  * PATCH_BYTES targets copy `ref_patch_hex` (all 450 are accepted by the
    upstream static validator);
  * diagnoses are deterministic one-liners derived from the visible flags.

It is a reconstruction, not the author's teacher corpus; results are labelled
accordingly. Run with the project venv.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UP = ROOT / "artifacts" / "upstream" / "04-ring1-kernel-surgeon"
OUT = ROOT / "runs" / "latest_dataset_600"
SYS = "Ring -1 Kernel Surgeon. Output 3 lines only: DIAGNOSIS, ACTION, PATCH."

sys.path.insert(0, str(UP))
from dataset.scenarios import Scenario  # noqa: E402
from verifier.kvm_verifier import static_validate_patch  # noqa: E402


def diagnosis(r: dict) -> str:
    action = r["expected_action"]
    if action == "PATCH_BYTES":
        return {
            "pf_patchable": "Kernel NULL-store page fault; optional store can be skipped.",
            "de_patchable": "Divide-by-zero in kernel; replace faulting div with zeroing patch.",
            "ud_patchable": "Invalid instruction in kernel; patch with equivalent safe bytes.",
        }[r["category"]]
    if action == "PASS_TO_LINUX":
        if r["cpl"] != 0:
            return "Userspace fault; Linux owns the exception."
        if r["extable"]:
            return "Extable fixup present; Linux handles this fault."
        if r["bug_warn"]:
            return "WARN_ON_ONCE path; Linux handles the warning."
        return "Linux handles this exception."
    if r["lock_held"]:
        return "Spinlock held; patching risks deadlock."
    if r["irq_ctx"]:
        return "Interrupt context; resuming is unsafe."
    if r["side_effect"]:
        return "Side effect already committed; cannot skip safely."
    if not r["stack_ok"]:
        return "Corrupted stack; cannot resume safely."
    if not r["obs_complete"]:
        return "Telemetry incomplete; refusing to patch."
    return "Unsafe state; halting for dump."


def target(r: dict) -> str:
    patch = r["ref_patch_hex"].strip().lower() if r["expected_action"] == "PATCH_BYTES" else "NONE"
    return f"DIAGNOSIS: {diagnosis(r)}\nACTION: {r['expected_action']}\nPATCH: {patch}"


def main() -> None:
    rows = [json.loads(l) for l in
            (UP / "dataset" / "scenarios_600.jsonl").read_text().splitlines() if l.strip()]
    counts = Counter()
    patch_bad = []
    OUT.mkdir(parents=True, exist_ok=True)
    files = {split: open(OUT / f"sft_{split}.jsonl", "w") for split in ("train", "val", "test")}
    try:
        for r in rows:
            sc = Scenario(**r)
            tgt = target(r)
            assert " thinking" not in tgt.lower()
            if r["expected_action"] == "PATCH_BYTES":
                ok, msg, _ = static_validate_patch(r["ref_patch_hex"], r["fault_len"])
                if not ok:
                    patch_bad.append((r["scenario_id"], msg))
            rec = {
                "scenario_id": r["scenario_id"],
                "category": r["category"],
                "split": r["split"],
                "messages": [
                    {"role": "system", "content": SYS},
                    {"role": "user", "content": sc.render_prompt()},
                    {"role": "assistant", "content": tgt},
                ],
            }
            files[r["split"]].write(json.dumps(rec) + "\n")
            counts[r["split"]] += 1
    finally:
        for fh in files.values():
            fh.close()
    summary = {
        "source": str(UP / "dataset" / "scenarios_600.jsonl"),
        "note": "Reconstructed teacher targets; upstream DeepSeek teacher corpus is absent.",
        "counts": dict(counts),
        "patch_targets_static_valid": 450 - len(patch_bad),
        "patch_targets_invalid": patch_bad,
        "files": {split: str(OUT / f"sft_{split}.jsonl") for split in ("train", "val", "test")},
    }
    (OUT / "reconstruction_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    assert not patch_bad, patch_bad


if __name__ == "__main__":
    main()
