#!/usr/bin/env python3
"""Calibrate the hard-coded 2.3 GHz TSC divisor against this host and show
how the reported latency depends on the host clock.
"""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from r1audit.util import ROOT, RESULTS, load_config, now_utc, run, write_json

C = r'''
#define _GNU_SOURCE
#include <stdio.h>
#include <stdint.h>
#include <time.h>
#include <unistd.h>
static inline uint64_t rdtsc(void) {
    unsigned lo, hi;
    __asm__ __volatile__("rdtsc" : "=a"(lo), "=d"(hi));
    return ((uint64_t)hi << 32) | lo;
}
static double now_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec / 1e9;
}
int main(void) {
    for (int i = 0; i < 5; i++) {
        double t0 = now_s();
        uint64_t c0 = rdtsc();
        usleep(200000);
        uint64_t c1 = rdtsc();
        double t1 = now_s();
        printf("%.9f %.0f\n", t1 - t0, (double)(c1 - c0));
    }
    return 0;
}
'''


def main() -> None:
    cfg = load_config()
    src = ROOT / "artifacts" / "upstream" / cfg["upstream"]["subdir"]
    tools = ROOT / "tools"
    tools.mkdir(exist_ok=True)
    cpath = tools / "tsc_probe.c"
    cpath.write_text(C)
    binpath = tools / "tsc_probe"
    build = run(["gcc", "-O2", "-o", str(binpath), str(cpath)])
    if build["returncode"] != 0:
        raise SystemExit(build["stderr"])
    probe = run([str(binpath)], timeout=30)
    samples = []
    for line in probe["stdout"].splitlines():
        sec, cyc = line.split()
        samples.append({"seconds": float(sec), "cycles": float(cyc),
                        "hz": float(cyc) / float(sec)})
    hz = statistics.median(s["hz"] for s in samples)
    assumed = float(cfg["reported"]["assumed_tsc_hz"])
    ratio = hz / assumed

    # If the hypervisor displayed 11.1 s, what true time did it measure?
    true_for_111 = 11.1 * assumed / hz
    # Reporting error across plausible host clocks.
    clock_table = []
    for ghz in (2.0, 2.111954268, 2.3, 2.5, 3.0, 3.5, 4.0, 5.0):
        h = ghz * 1e9
        clock_table.append({
            "host_ghz": ghz,
            "displayed_s_for_true_11_1_s": round(11.1 * h / assumed, 3),
            "relative_display_error_pct": round(100 * (h / assumed - 1), 3),
            "true_s_for_displayed_11_1_s": round(11.1 * assumed / h, 3),
        })

    # Code-level facts.
    code = (src / "hv" / "surgeon.c").read_text()
    timing_line = next((i + 1 for i, l in enumerate(code.splitlines())
                        if "2300000" in l), None)
    asm = (src / "hv" / "svm_asm.asm").read_text()
    any_11_1 = run(["grep", "-rn", "11\\.1", str(src)])

    result = {
        "generated_at": now_utc(),
        "host": {
            "cpu": next((l.split(":", 1)[1].strip()
                         for l in Path("/proc/cpuinfo").read_text().splitlines()
                         if l.startswith("model name")), "unknown"),
            "invariant_tsc_flag": any("constant_tsc" in l and "nonstop_tsc" in l
                                      for l in Path("/proc/cpuinfo").read_text().splitlines()
                                      if l.startswith("flags")),
        },
        "samples": samples,
        "tsc_hz_median": round(hz, 3),
        "tsc_hz_min": round(min(s["hz"] for s in samples), 3),
        "tsc_hz_max": round(max(s["hz"] for s in samples), 3),
        "assumed_hz": assumed,
        "ratio_actual_over_assumed": round(ratio, 6),
        "displayed_over_true": round(ratio, 6),
        "display_error_pct": round(100 * (ratio - 1), 3),
        "true_over_displayed": round(1 / ratio, 6),
        "true_seconds_if_displayed_11_1": round(true_for_111, 3),
        "clock_dependence_table": clock_table,
        "code": {
            "line": timing_line,
            "line_text": code.splitlines()[timing_line - 1].strip() if timing_line else None,
            "divisor": 2300000,
            "read_tsc_source": "hv/svm_asm.asm:96 (rdtsc; no lfence/rdtscp in source)",
            "rdtsc_serializing": False,
        },
        "readme_contains_11_1": any_11_1["returncode"] == 0,
        "readme_11_1_matches": any_11_1["stdout"].strip(),
    }
    write_json(RESULTS / "timing_audit.json", result)
    print(f"[timing] TSC {hz/1e9:.6f} GHz; assumed {assumed/1e9:.2f} GHz; "
          f"display error {100*(ratio-1):.2f}%")
    print(f"[timing] displayed 11.1 s corresponds to {true_for_111:.2f} s true on this host")
    print(f"[timing] '11.1' literal in upstream: {result['readme_contains_11_1']}")


if __name__ == "__main__":
    main()
