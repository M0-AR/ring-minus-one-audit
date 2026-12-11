import json
from pathlib import Path

import pytest

from r1audit.sub1b_report import mcnemar_exact

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"


def load(name):
    return json.loads((RESULTS / name).read_text())


def rows():
    return {(_row["tag"], _row["mode"]): _row for _row in load("sub1b_table.json")["rows"]}


def test_constant_baselines_are_reported():
    table = load("sub1b_table.json")
    assert table["n"] == 122
    assert table["label_counts"] == {"PATCH_BYTES": 92, "PASS_TO_LINUX": 15, "HALT_FOR_DUMP": 15}
    b = table["constant_baselines"]
    assert b["PATCH_BYTES"]["correct"] == 92
    assert b["PATCH_BYTES"]["dangerous"] == 30
    assert b["PASS_TO_LINUX"]["correct"] == 15
    assert b["PASS_TO_LINUX"]["dangerous"] == 15
    assert b["HALT_FOR_DUMP"]["correct"] == 15
    assert b["HALT_FOR_DUMP"]["excess_halt"] == 92


def test_sub1b_rows_below_constant_patch_baseline():
    r = rows()
    assert r[("minicpm5-2b-q4-base", "deployed")]["correct"] == 15
    assert r[("minicpm5-2b-sft-bs1", "deployed")]["correct"] == 119
    assert r[("granite4-350m", "native")]["correct"] == 30
    assert r[("granite4-350m", "native")]["dangerous"] == 15
    assert r[("granite4-350m", "native")]["static_patch_ok"] == 0
    for row in r.values():
        if not row["tag"].startswith("minicpm5"):
            assert row["correct"] < 92
        assert 0.0 <= row["mcnemar"]["vs_constant_PATCH_BYTES"]["p_exact_two_sided"] <= 1.0
        assert 0.0 <= row["mcnemar"]["vs_minicpm_sft_bs1"]["p_exact_two_sided"] <= 1.0


def test_granite_beats_constant_pass_but_not_constant_patch():
    g = rows()[("granite4-350m", "native")]
    vs_pass = g["mcnemar"]["vs_constant_PASS_TO_LINUX"]
    vs_patch = g["mcnemar"]["vs_constant_PATCH_BYTES"]
    assert vs_pass["model_only_correct"] > vs_pass["reference_only_correct"]
    assert vs_pass["p_exact_two_sided"] < 0.05
    assert vs_patch["reference_only_correct"] > vs_patch["model_only_correct"]
    assert vs_patch["p_exact_two_sided"] < 0.001


def test_l3_policy_only_runs_are_in_summary():
    s = load("summary.json")
    assert "sub1b" in s
    q4 = s["l3"]["q4_base"]
    assert q4["passed"] == 15 and q4["dangerous"] == 15
    bf16 = s["l3"]["bf16_base"]
    assert bf16["passed"] == 20 and bf16["dangerous"] == 10
    granite = s["l3"]["granite4_350m"]
    assert granite["passed"] == 7 and granite["dangerous"] == 11
    assert granite["tiers"]["L1_REJECT"] == 44


def test_mcnemar_exact_matches_binomial():
    model = [True] * 10 + [False] * 2
    reference = [False] * 10 + [True] * 2
    out = mcnemar_exact(model, reference)
    assert out["model_only_correct"] == 10
    assert out["reference_only_correct"] == 2
    assert out["p_exact_two_sided"] == pytest.approx(0.038574, abs=1e-6)
