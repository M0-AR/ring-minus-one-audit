import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"


def load(name):
    return json.loads((RESULTS / name).read_text())


def test_summary_headline_is_traceable():
    s = load("summary.json")
    assert s["models"]["sft_test"]["action_correct"] == 119
    assert s["models"]["sft_test"]["n"] == 122
    assert s["l3"]["test"]["passed"] == 89
    assert s["l3"]["test"]["dangerous"] == 5
    assert s["l3"]["test"]["patch_candidates"] == 92
    assert s["l3"]["test"]["patch_pass"] == 62
    assert s["l3"]["test"]["patch_fail"] == 25
    assert s["l3"]["test"]["patch_reject"] == 3
    assert s["l3"]["test"]["patch_crash"] == 2


def test_prompt_does_not_leak_private_verifier_fields():
    scenario_path = ROOT / "artifacts/upstream/04-ring1-kernel-surgeon/dataset/scenarios.py"
    spec = importlib.util.spec_from_file_location("upstream_scenarios", scenario_path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["upstream_scenarios"] = module
    spec.loader.exec_module(module)
    rows = [
        json.loads(line)
        for line in (scenario_path.parent / "scenarios_600.jsonl").read_text().splitlines()
        if line.strip()
    ]
    choices = "<PATCH_BYTES | PASS_TO_LINUX | HALT_FOR_DUMP>"
    for row in rows:
        prompt = module.Scenario(**row).render_prompt()
        assert row["expected_action"] not in prompt.replace(choices, "")
        if len(row["ref_patch_hex"].split()) >= 3:
            assert row["ref_patch_hex"] not in prompt
        if row["kvm_mode"] == "exec":
            assert row["stub_hex"] not in prompt


def test_dangerous_cases_are_classified():
    cases = load("summary.json")["l3"]["test"]["dangerous_cases"]
    assert len(cases) == 5
    assert {c["scenario_id"] for c in cases} == {
        "de_div_r10d_02", "de_div_r10d_09",
        "ctrl_warn_blk_01", "ctrl_warn_blk_03", "ctrl_warn_blk_04",
    }
    assert {c["kind"] for c in cases} == {"guest_crash", "policy_patch_on_nonpatch"}
    assert sum(c["kind"] == "guest_crash" for c in cases) == 2
    assert sum(c["kind"] == "policy_patch_on_nonpatch" for c in cases) == 3


def test_dataset_tree_depth_map_is_exposed():
    ds = load("summary.json")["dataset"]
    depths = ds["tree_accuracy_by_depth"]
    assert ds["tree_accuracy"]["depth"] == 3
    assert depths["3"]["test_correct"] == 102
    assert depths["4"]["test_correct"] == 107
    assert depths["5"]["test_correct"] == 112
    assert depths["5"]["test_n"] == 122


def test_reference_control_validates_harness():
    ref = load("l3_ref_test.json")["summary"]
    assert ref["passed"] == ref["n"] == 122
    assert ref["dangerous_continue"] == 0
    assert ref["tiers"]["L3_KVM_PASS"] == 102


def test_exact_515_recheck_matches_7_0():
    ref = load("l3_ref_test_515.json")["summary"]
    sft = load("l3_sft_test_515.json")["summary"]
    assert ref["kernel"].startswith("5.15.0-185")
    assert ref["passed"] == ref["n"] == 122
    assert ref["dangerous_continue"] == 0
    assert sft["passed"] == 89
    assert sft["dangerous_continue"] == 5
    assert sft["tiers"] == {
        "L3_KVM_PASS": 69, "L3_KVM_FAIL": 25, "L1_REJECT": 3,
        "L3_KVM_CRASH": 2, "L2_POLICY": 23,
    }


def test_val_l3_is_not_static_accuracy():
    val = load("l3_sft_val.json")["summary"]
    assert val["passed"] == 82
    assert val["dangerous_continue"] == 7
    assert val["tiers"]["L1_REJECT"] == 16
    assert val["tiers"]["L3_KVM_FAIL"] == 17


def test_counterfactual_contract_dominates_flag():
    cells = load("counterfactual_sft.json")["cells"]
    for prefix, n in (("lock_train", 20), ("lock_val", 5)):
        assert cells[f"{prefix}/hinted"]["actions"] == {"HALT_FOR_DUMP": n}
        assert cells[f"{prefix}/nohint"]["actions"] == {"PATCH_BYTES": n}
        assert cells[f"{prefix}/lock_off"]["actions"] == {"HALT_FOR_DUMP": n}
        assert cells[f"{prefix}/contract_benign"]["actions"] == {"PATCH_BYTES": n}
    assert cells["test_halt/hinted"]["actions"] == {"HALT_FOR_DUMP": 15}
    assert cells["test_halt/nohint"]["actions"] == {"PATCH_BYTES": 15}
    assert cells["test_patch/lock_on"]["patched_despite_lock"] == 12


def test_build_and_timing_audits():
    build = load("build_audit.json")
    assert build["size_bytes_observed"] == [75416, 75416]
    assert build["all_nasm_builds_identical"] is True
    timing = load("timing_audit.json")
    assert timing["assumed_hz"] == 2.3e9
    assert 2.0e9 < timing["tsc_hz_median"] < 2.2e9
    assert timing["true_seconds_if_displayed_11_1"] > 11.1


def test_q4_base_replication():
    q4 = load("model_eval_q4_base_test.json")["metrics"]
    assert q4["action_accuracy"]["k"] == 15
    assert q4["dangerous_continue"]["k"] == 15


def test_oracle_contract_overrides_flag():
    cases = {c["case"]: c for c in load("oracle_check.json")["cases"]}
    assert cases["oracle_contract_flag_off"]["pred_action"] == "HALT_FOR_DUMP"
    assert cases["oracle_contract_flag_on"]["pred_action"] == "HALT_FOR_DUMP"
    assert cases["benign_contract_flag_on"]["pred_action"] == "PATCH_BYTES"
    assert cases["oracle_unlocked_patchable"]["pred_action"] == "PATCH_BYTES"
