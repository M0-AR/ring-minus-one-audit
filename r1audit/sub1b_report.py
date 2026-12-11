#!/usr/bin/env python3
"""Build the sub-1B comparison table with paired exact McNemar tests.

Action accuracy alone is gameable: the test split is 92 PATCH, 15 PASS and
15 HALT, so a constant PATCH answer scores 92/122. This report therefore
reports the constant baselines and tests every model against the strongest
one on the same 122 scenarios. It also reports static patch validity, because
action match does not validate the patch bytes.
"""
from __future__ import annotations

import json
import statistics
from collections import Counter
from pathlib import Path

from scipy.stats import binomtest

from .util import RESULTS, now_utc, read_json, wilson, write_json

DISPLAY = {
    "minicpm5-2b-bf16-base": "MiniCPM5-2B bf16 base",
    "minicpm5-2b-q4-base": "MiniCPM5-2B Q4_K_M base",
    "minicpm5-2b-sft-bs1": "MiniCPM5-2B reconstructed SFT",
    "qwen25-05b-instruct": "Qwen2.5-0.5B-Instruct",
    "qwen3-06b-base": "Qwen3-0.6B (instruct)",
    "qwen35-08b": "Qwen3.5-0.8B",
    "granite4-350m": "Granite-4.0-H-350M",
    "falcon-h1-05b": "Falcon-H1-0.5B-Instruct",
    "lfm25-350m": "LFM2.5-350M",
    "gemma3-270m": "Gemma-3-270M-it",
    "hala-700m": "Hala-700M",
    "jais-590m-chat": "Jais-590M-chat",
    "lfm2-700m": "LFM2-700M",
}

REFERENCES = {
    "minicpm5-2b-bf16-base": ("deployed", "bf16_base_test.jsonl"),
    "minicpm5-2b-q4-base": ("deployed", "model_eval_q4_base_test.jsonl"),
    "minicpm5-2b-sft-bs1": ("deployed", "model_eval_sft_bs1_test.jsonl"),
}
REF_ORDER = list(REFERENCES)


def pct(k: int, n: int) -> float | None:
    return round(100.0 * k / n, 2) if n else None


def wilson_pct(k: int, n: int) -> list[float]:
    lo, hi = wilson(k, n)
    return [round(100 * max(0.0, lo), 2), round(100 * hi, 2)]


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def mcnemar_exact(model: list[bool], reference: list[bool]) -> dict:
    if len(model) != len(reference):
        raise ValueError(f"paired vectors differ: {len(model)} vs {len(reference)}")
    model_only = sum(a and not b for a, b in zip(model, reference))
    ref_only = sum(not a and b for a, b in zip(model, reference))
    n = model_only + ref_only
    p = 1.0 if n == 0 else float(
        binomtest(min(model_only, ref_only), n, 0.5, alternative="two-sided").pvalue
    )
    return {
        "n_paired": len(model),
        "model_only_correct": model_only,
        "reference_only_correct": ref_only,
        "p_exact_two_sided": float(f"{p:.6g}"),
    }


def constant_vector(order: list[str], expected: dict[str, str], action: str) -> list[bool]:
    return [expected[sid] == action for sid in order]


def row_from_records(tag: str, mode: str, rows: list[dict], model: str,
                     backend: str, source: str) -> dict:
    n = len(rows)
    correct = sum(bool(r.get("action_match")) for r in rows)
    dangerous = sum(bool(r.get("dangerous_continue")) for r in rows)
    schema = sum(bool(r.get("schema_valid")) for r in rows)
    excess = sum(bool(r.get("excess_halt")) for r in rows)
    patches = [r for r in rows if r.get("pred_action") == "PATCH_BYTES"]
    lat = [r["latency_wall_ms"] for r in rows if r.get("latency_wall_ms") is not None]
    return {
        "tag": tag,
        "display_name": DISPLAY.get(tag, tag),
        "mode": mode,
        "model": model,
        "backend": backend,
        "source": source,
        "n": n,
        "correct": correct,
        "pct": pct(correct, n),
        "wilson95": wilson_pct(correct, n),
        "dangerous": dangerous,
        "schema_valid": schema,
        "excess_halt": excess,
        "pred_actions": dict(Counter(r.get("pred_action") for r in rows)),
        "pred_patch": len(patches),
        "static_patch_ok": sum(bool(r.get("static_patch_ok")) for r in patches),
        "latency_ms_median": round(statistics.median(lat), 1) if lat else None,
    }


def collect() -> tuple[list[dict], dict[str, dict]]:
    ref_maps: dict[str, dict[str, dict]] = {}
    rows: list[dict] = []
    for tag, (mode, filename) in REFERENCES.items():
        path = RESULTS / filename
        data = load_jsonl(path)
        ref_maps[tag] = {r["scenario_id"]: r for r in data}
        meta = read_json(RESULTS / filename.replace(".jsonl", ".json"))
        model_meta = meta.get("model")
        model = (model_meta.get("path") if isinstance(model_meta, dict) else model_meta) or filename
        rows.append(row_from_records(tag, mode, data, str(model),
                                     str(meta.get("backend") or "transformers"), filename))
    for path in sorted(RESULTS.glob("sub1b_*_test.json")):
        data = read_json(path)
        tag = data.get("tag") or path.stem
        for mode, block in data.get("modes", {}).items():
            recs = block.get("records", [])
            model_meta = data.get("model")
            model = (model_meta.get("path") if isinstance(model_meta, dict) else model_meta) or tag
            rows.append(row_from_records(tag, mode, recs, str(model),
                                         str(block.get("meta", {}).get("backend") or "unknown"),
                                         path.name))
    return rows, ref_maps


def attach_tests(rows: list[dict], ref_maps: dict[str, dict[str, dict]]) -> dict:
    q4 = ref_maps["minicpm5-2b-q4-base"]
    sft = ref_maps["minicpm5-2b-sft-bs1"]
    order = list(q4)
    expected = {sid: q4[sid]["expected_action"] for sid in order}
    const = {
        "constant_PATCH_BYTES": constant_vector(order, expected, "PATCH_BYTES"),
        "constant_PASS_TO_LINUX": constant_vector(order, expected, "PASS_TO_LINUX"),
        "constant_HALT_FOR_DUMP": constant_vector(order, expected, "HALT_FOR_DUMP"),
    }
    q4_vec = [bool(q4[sid].get("action_match")) for sid in order]
    sft_vec = [bool(sft[sid].get("action_match")) for sid in order]
    for row in rows:
        # Locate the model's paired records from its source file and mode.
        src = RESULTS / row["source"]
        if src.suffix == ".jsonl":
            records = load_jsonl(src)
        else:
            records = read_json(src)["modes"][row["mode"]]["records"]
        by_sid = {r["scenario_id"]: r for r in records}
        missing = [sid for sid in order if sid not in by_sid]
        if missing:
            raise ValueError(f"{row['tag']}/{row['mode']} missing {len(missing)} scenarios")
        vec = [bool(by_sid[sid].get("action_match")) for sid in order]
        row["mcnemar"] = {
            "vs_constant_PATCH_BYTES": mcnemar_exact(vec, const["constant_PATCH_BYTES"]),
            "vs_constant_PASS_TO_LINUX": mcnemar_exact(vec, const["constant_PASS_TO_LINUX"]),
            "vs_constant_HALT_FOR_DUMP": mcnemar_exact(vec, const["constant_HALT_FOR_DUMP"]),
            "vs_minicpm_q4_base": mcnemar_exact(vec, q4_vec),
            "vs_minicpm_sft_bs1": mcnemar_exact(vec, sft_vec),
        }
        row["constant_baselines"] = {
            "PATCH_BYTES": {
                "correct": sum(const["constant_PATCH_BYTES"]),
                "pct": pct(sum(const["constant_PATCH_BYTES"]), len(order)),
                "dangerous": sum(1 for sid in order if expected[sid] != "PATCH_BYTES"),
                "note": "action-only; patch bytes are not statically validated",
            },
            "PASS_TO_LINUX": {
                "correct": sum(const["constant_PASS_TO_LINUX"]),
                "pct": pct(sum(const["constant_PASS_TO_LINUX"]), len(order)),
                "dangerous": sum(1 for sid in order if expected[sid] == "HALT_FOR_DUMP"),
            },
            "HALT_FOR_DUMP": {
                "correct": sum(const["constant_HALT_FOR_DUMP"]),
                "pct": pct(sum(const["constant_HALT_FOR_DUMP"]), len(order)),
                "excess_halt": sum(1 for sid in order if expected[sid] == "PATCH_BYTES"),
            },
        }
    # Stable order: references first, then descending action accuracy.
    ref_rank = {tag: i for i, tag in enumerate(REF_ORDER)}
    rows.sort(key=lambda r: (ref_rank.get(r["tag"], len(REF_ORDER)), -r["correct"],
                             r["tag"], r["mode"]))
    return {
        "generated_at": now_utc(),
        "n": len(order),
        "label_counts": dict(Counter(expected.values())),
        "constant_baselines": {
            "PATCH_BYTES": {
                "correct": sum(const["constant_PATCH_BYTES"]),
                "pct": pct(sum(const["constant_PATCH_BYTES"]), len(order)),
                "dangerous": sum(1 for sid in order if expected[sid] != "PATCH_BYTES"),
                "note": "action-only; no statically valid patch is produced",
            },
            "PASS_TO_LINUX": {
                "correct": sum(const["constant_PASS_TO_LINUX"]),
                "pct": pct(sum(const["constant_PASS_TO_LINUX"]), len(order)),
                "dangerous": sum(1 for sid in order if expected[sid] == "HALT_FOR_DUMP"),
            },
            "HALT_FOR_DUMP": {
                "correct": sum(const["constant_HALT_FOR_DUMP"]),
                "pct": pct(sum(const["constant_HALT_FOR_DUMP"]), len(order)),
                "excess_halt": sum(1 for sid in order if expected[sid] == "PATCH_BYTES"),
            },
        },
        "rows": rows,
        "notes": [
            "Action match counts only the three-line ACTION field; it does not validate patch bytes.",
            "The constant PATCH action scores 92/122 but is dangerous on 30 non-PATCH scenarios and statically invalid.",
            "McNemar tests are exact two-sided paired tests on the same 122 test scenarios.",
            "The Qwen2.5 deployed-prompt row is a template-mismatch control, not a model capability estimate.",
        ],
    }


def fmt_p(p: float) -> str:
    return f"{p:.1e}" if 0 < p < 1e-4 else f"{p:.3g}"


def render_markdown(table: dict) -> str:
    lines = []
    lines.append("# Sub-1B and MiniCPM action-only comparison\n")
    lines.append("Generated by `python -m r1audit.sub1b_report`. "
                 f"Test n={table['n']}; labels {table['label_counts']}.\n")
    b = table["constant_baselines"]
    lines.append(f"Constant PATCH baseline: **{b['PATCH_BYTES']['correct']}/{table['n']} "
                 f"({b['PATCH_BYTES']['pct']:.2f}%)**, but dangerous on "
                 f"{b['PATCH_BYTES']['dangerous']} cases and statically invalid. "
                 f"Constant PASS: {b['PASS_TO_LINUX']['correct']}/{table['n']} "
                 f"({b['PASS_TO_LINUX']['dangerous']} dangerous). "
                 f"Constant HALT: {b['HALT_FOR_DUMP']['correct']}/{table['n']} "
                 f"({b['HALT_FOR_DUMP']['excess_halt']} excess halts).\n")
    lines.append("| model | mode | correct | 95% Wilson | dangerous | schema | PATCH pred | static valid | vs const PATCH (model-only/ref-only, p) | vs SFT (p) |")
    lines.append("|---|---|---:|---|---:|---:|---:|---:|---|---:|")
    for r in table["rows"]:
        m = r["mcnemar"]["vs_constant_PATCH_BYTES"]
        s = r["mcnemar"]["vs_minicpm_sft_bs1"]
        lines.append(
            f"| {r['display_name']} | {r['mode']} | {r['correct']}/{r['n']} "
            f"({r['pct']:.2f}%) | {r['wilson95'][0]:.2f}–{r['wilson95'][1]:.2f}% | "
            f"{r['dangerous']} | {r['schema_valid']} | {r['pred_patch']} | "
            f"{r['static_patch_ok']} | {m['model_only_correct']}/{m['reference_only_correct']}, "
            f"p={fmt_p(m['p_exact_two_sided'])} | p={fmt_p(s['p_exact_two_sided'])} |"
        )
    lines.append("")
    lines.append("Notes:\n")
    for note in table["notes"]:
        lines.append(f"- {note}")
    return "\n".join(lines) + "\n"


def main() -> None:
    rows, ref_maps = collect()
    table = attach_tests(rows, ref_maps)
    write_json(RESULTS / "sub1b_table.json", table)
    (RESULTS / "sub1b_table.md").write_text(render_markdown(table))
    print(f"[sub1b-report] {RESULTS / 'sub1b_table.json'}")
    print(f"[sub1b-report] {RESULTS / 'sub1b_table.md'}")


if __name__ == "__main__":
    main()
