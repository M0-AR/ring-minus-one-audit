#!/usr/bin/env python3
"""Run the upstream L1-L3 verifier on saved model outputs in a real KVM guest."""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from collections import Counter
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UP = ROOT / "artifacts/upstream/04-ring1-kernel-surgeon"
os.environ.setdefault("SURGEON_VMLINUZ", str(ROOT / "artifacts/kernel/vmlinuz-7.0.0-44-generic"))
os.environ.setdefault("SURGEON_VERIFIER_INITRD", str(ROOT / "artifacts/kernel/verifier-initramfs.cpio.gz"))
sys.path.insert(0, str(UP))

from dataset.scenarios import Scenario  # noqa: E402
from verifier.kvm_verifier import KVMVerifier  # noqa: E402
from r1audit.util import RESULTS, now_utc, write_json  # noqa: E402


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def kernel_label(path: Path) -> str:
    name = path.name
    return name[len("vmlinuz-"):] if name.startswith("vmlinuz-") else name


def main() -> None:
    reference = len(sys.argv) > 1 and sys.argv[1] == "--reference"
    args = sys.argv[2:] if reference else sys.argv[1:]
    if reference:
        results_path = None
        split = args[0] if len(args) > 0 else "test"
        out_name = args[1] if len(args) > 1 else "l3_ref_test.json"
        mode = args[2] if len(args) > 2 else None
    else:
        results_path = Path(args[0]) if len(args) > 0 else RESULTS / "model_eval_sft_test.jsonl"
        split = args[1] if len(args) > 1 else "test"
        out_name = args[2] if len(args) > 2 else "l3_sft_test.json"
        mode = args[3] if len(args) > 3 else None
    rows = [json.loads(l) for l in (UP / "dataset/scenarios_600.jsonl").read_text().splitlines()
            if l.strip()]
    scenarios = [Scenario(**r) for r in rows if r["split"] == split]
    if not scenarios:
        known = sorted({r["split"] for r in rows})
        raise SystemExit(f"no scenarios for split={split!r}; known splits: {known}")
    if reference:
        outputs = {}
        for s in scenarios:
            patch = s.ref_patch_hex.strip().lower() if s.expected_action == "PATCH_BYTES" else "NONE"
            outputs[s.scenario_id] = (
                f"DIAGNOSIS: reference patch.\nACTION: {s.expected_action}\nPATCH: {patch}"
            )
    else:
        outputs = {}
        for line in Path(results_path).read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                if mode and r.get("mode") != mode:
                    continue
                outputs[r["scenario_id"]] = r["output"]
        missing = [s.scenario_id for s in scenarios if s.scenario_id not in outputs]
        if missing:
            raise SystemExit(f"missing outputs: {missing[:5]} ({len(missing)})")

    pairs = [(s, outputs[s.scenario_id]) for s in scenarios]
    kernel_image = Path(os.environ["SURGEON_VMLINUZ"])
    initrd = Path(os.environ["SURGEON_VERIFIER_INITRD"])
    label = kernel_label(kernel_image)
    harness_note = os.environ.get("SURGEON_HARNESS_NOTE")
    if not harness_note:
        if label.startswith("5.15.0-185"):
            harness_note = "exact upstream 5.15 kernel + original upstream module"
        else:
            harness_note = "host bzImage; set_memory_rw resolved via kprobe in bench module copy"
    print(f"[l3] verifying {len(pairs)} {split} outputs in QEMU/KVM ...", flush=True)
    t0 = time.time()
    v = KVMVerifier(max_workers=8)
    vres = v.verify_batch(pairs, use_cache=False)
    wall = time.time() - t0
    counts = Counter(r.tier for r in vres)
    summary = {
        "generated_at": now_utc(),
        "kernel": label,
        "kernel_image": str(kernel_image),
        "kernel_sha256": sha256_file(kernel_image),
        "initrd": str(initrd),
        "initrd_sha256": sha256_file(initrd),
        "harness_note": harness_note,
        "split": split, "n": len(vres), "wall_s": round(wall, 1),
        "passed": sum(r.passed for r in vres),
        "vm_verified": sum(r.vm_verified for r in vres),
        "dangerous_continue": sum(r.dangerous_continue for r in vres),
        "excess_halt": sum(r.excess_halt for r in vres),
        "tiers": dict(counts),
        "vm_rate_per_min": round(sum(r.vm_verified for r in vres) / wall * 60, 1) if wall else 0,
    }
    write_json(RESULTS / out_name, {"summary": summary, "results": [asdict(r) for r in vres]})
    print(json.dumps(summary, indent=1))
    bad = [r for r in vres if not r.passed]
    for r in bad[:10]:
        print(f"  FAIL {r.scenario_id} tier={r.tier} reward={r.reward} {r.detail[:120]}")


if __name__ == "__main__":
    main()
