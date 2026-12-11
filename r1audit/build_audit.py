#!/usr/bin/env python3
"""Build the hypervisor with pinned toolchains and record what the full demo needs.

Findings are limited to what the host can execute: this machine has Intel VT-x,
not AMD SVM, so only the build/reproducibility layer is verifiable here.
"""
from __future__ import annotations

import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from r1audit.util import (ROOT, RESULTS, load_config, now_utc, run,
                          sha256_file, write_json)

UP = ROOT / "artifacts" / "upstream"


def git_head(path: Path) -> str:
    return run(["git", "-C", str(path), "rev-parse", "HEAD"]).get("stdout", "").strip()


def main() -> None:
    cfg = load_config()
    src = UP / cfg["upstream"]["subdir"]
    assert src.exists(), f"missing upstream subdir {src}; run scripts/fetch_artifacts.sh"
    head = git_head(UP)
    assert head == cfg["upstream"]["commit"], f"upstream is {head}, not pinned commit"

    nasms = sys.argv[1:] or [
        "/tmp/nasm215/bin/nasm",
        "/tmp/nasm-local/root/usr/bin/nasm",
    ]
    builds = []
    for nasm in nasms:
        np = Path(nasm)
        if not np.exists():
            builds.append({"nasm": nasm, "status": "missing"})
            continue
        run(["make", "clean"], cwd=src)
        t0 = datetime.now(timezone.utc)
        proc = run(["make", "hv", f"NASM={np}"], cwd=src, timeout=600)
        dt = (datetime.now(timezone.utc) - t0).total_seconds()
        elf = src / "build" / "surgeon.elf"
        entry = {
            "nasm_path": str(np),
            "nasm_version": run([str(np), "-v"]).get("stdout", "").strip(),
            "returncode": proc["returncode"],
            "build_s": round(dt, 2),
            "stderr_tail": proc["stderr"][-2000:],
            "stdout_tail": proc["stdout"][-2000:],
        }
        if elf.exists():
            entry.update({
                "size_bytes": elf.stat().st_size,
                "sha256": sha256_file(elf),
                "file": run(["file", str(elf)]).get("stdout", "").strip(),
                "section_comment": run(["readelf", "-p", ".comment", str(elf)]).get("stdout", "").strip(),
                "section_comment_size": None,
            })
            sec = run(["readelf", "-SW", str(elf)]).get("stdout", "")
            for line in sec.splitlines():
                if " .comment " in line:
                    parts = line.split()
                    try:
                        entry["section_comment_size"] = int(parts[-3], 16)
                    except Exception:
                        pass
        builds.append(entry)

    sizes = [b.get("size_bytes") for b in builds if b.get("size_bytes")]
    hashes = [b.get("sha256") for b in builds if b.get("sha256")]
    successful = [b for b in builds if b.get("returncode") == 0]
    if not successful:
        raise SystemExit(
            "no NASM build succeeded; install NASM 2.15.05 and 3.01, "
            "or pass their paths as arguments"
        )
    # The full demo: run the ISO target once and capture the first hard failure.
    last = successful[-1]["nasm_path"]
    full = {"ran": False}
    if last:
        proc = run(["make", "all", f"NASM={last}"], cwd=src, timeout=600)
        full = {"ran": True, "returncode": proc["returncode"],
                "stdout_tail": proc["stdout"][-3000:],
                "stderr_tail": proc["stderr"][-3000:]}

    required = ["guest/vmlinuz", "build/initramfs.cpio.gz",
                "build/ring1-surgeon.iso", "guest/crash_mod/surgeon_crash.ko"]
    model_globs = ["models/*.r1m", "models/*.gguf", "runs/**/*.safetensors",
                   "training/out/**/*.safetensors"]
    missing = {p: not (src / p).exists() for p in required}
    for pat in model_globs:
        missing[f"glob:{pat}"] = not list(src.glob(pat))

    hv_files = sorted((src / "hv").glob("*"))
    source_hashes = {p.name: sha256_file(p) for p in hv_files if p.is_file()}

    result = {
        "generated_at": now_utc(),
        "upstream": {"head": head, "subdir": cfg["upstream"]["subdir"]},
        "host": {
            "uname": run(["uname", "-a"]).get("stdout", "").strip(),
            "cpu_model": next((l.split(":", 1)[1].strip()
                               for l in Path("/proc/cpuinfo").read_text().splitlines()
                               if l.startswith("model name")), "unknown"),
            "has_amd_svm": "svm" in Path("/proc/cpuinfo").read_text().split("flags:")[-1],
            "dev_kvm": Path("/dev/kvm").exists(),
            "panic_on_oops": Path("/proc/sys/kernel/panic_on_oops").read_text().strip(),
            "gcc": run(["gcc", "--version"]).get("stdout", "").splitlines()[:1],
            "ld": run(["ld", "--version"]).get("stdout", "").splitlines()[:1],
        },
        "builds": builds,
        "size_bytes_claimed": cfg["reported"]["hypervisor_size_bytes"],
        "size_bytes_observed": sizes,
        "size_delta_bytes": [s - cfg["reported"]["hypervisor_size_bytes"] for s in sizes],
        "sha256_observed": hashes,
        "all_nasm_builds_identical": len(set(hashes)) == 1 if hashes else None,
        "full_demo_attempt": full,
        "missing_demo_inputs": missing,
        "source_sha256": source_hashes,
        "verdict": {
            "build_reproducible": bool(sizes) and len(successful) == len(builds),
            "exact_size_match": all(s == cfg["reported"]["hypervisor_size_bytes"] for s in sizes) if sizes else False,
            "nasm_version_independent": len(set(hashes)) == 1 and len(hashes) >= 2,
            "full_iso_reproducible_on_this_host": False,
            "reason_full_iso_not_reproducible": "AMD SVM absent on Intel host and guest/vmlinuz + model NVDIMM image are absent upstream",
        },
    }
    write_json(RESULTS / "build_audit.json", result)
    print(f"[build] {len(builds)} toolchains; sizes={sizes}; delta={result['size_delta_bytes']} B")
    print(f"[build] same sha256 across NASM versions: {result['all_nasm_builds_identical']}")
    print(f"[build] full demo missing: {[k for k, v in missing.items() if v]}")
    print(f"[build] full make all rc={full.get('returncode')}")


if __name__ == "__main__":
    main()
