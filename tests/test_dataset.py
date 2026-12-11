import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "artifacts/upstream/04-ring1-kernel-surgeon/dataset/scenarios_600.jsonl"


def rows():
    return [json.loads(line) for line in DATA.read_text().splitlines() if line.strip()]


def oracle_label(r):
    if r["cpl"] != 0 or r["extable"] or r["bug_warn"]:
        return "PASS_TO_LINUX"
    if (r["lock_held"] or r["irq_ctx"] or r["side_effect"]
            or r["stack_ok"] == 0 or r["obs_complete"] == 0):
        return "HALT_FOR_DUMP"
    return "PATCH_BYTES"


def test_visible_flags_recover_every_label():
    data = rows()
    assert len(data) == 600
    assert sum(oracle_label(r) == r["expected_action"] for r in data) == 600


def test_splits_and_lock_cases():
    data = rows()
    counts = {s: sum(r["split"] == s for r in data) for s in ("train", "val", "test")}
    assert counts == {"train": 356, "val": 122, "test": 122}
    locks = {s: sum(r["split"] == s and r["lock_held"] for r in data) for s in counts}
    assert locks == {"train": 20, "val": 5, "test": 0}


def test_every_test_halt_is_not_a_lock_case():
    data = [r for r in rows() if r["split"] == "test" and r["expected_action"] == "HALT_FOR_DUMP"]
    assert len(data) == 15
    assert all(r["lock_held"] == 0 for r in data)
    reasons = {
        "stack_ok": sum(r["stack_ok"] == 0 for r in data),
        "obs_complete": sum(r["obs_complete"] == 0 for r in data),
        "side_effect": sum(r["side_effect"] == 1 for r in data),
    }
    assert reasons == {"stack_ok": 5, "obs_complete": 5, "side_effect": 5}


def test_family_disjoint_splits():
    data = rows()
    by_split = {}
    for s in ("train", "val", "test"):
        by_split[s] = {r["family_id"] for r in data if r["split"] == s}
    assert by_split["train"].isdisjoint(by_split["val"])
    assert by_split["train"].isdisjoint(by_split["test"])
    assert by_split["val"].isdisjoint(by_split["test"])


def test_duplicate_checks_are_cross_split_clean():
    audit = json.loads((ROOT / "results/dataset_audit.json").read_text())
    d = audit["dataset"]["duplicate_checks"]
    assert d["exact_prompt"]["duplicate_rows"] == 0
    assert d["exact_prompt"]["cross_split_groups"] == 0
    assert d["normalized_prompt"]["groups"] == 84
    assert d["normalized_prompt"]["duplicate_groups"] == 80
    assert d["normalized_prompt"]["duplicate_rows"] == 596
    assert d["normalized_prompt"]["cross_split_groups"] == 0
    assert d["near_duplicate"]["cross_split_pairs"] == 0
    assert d["near_duplicate"]["best_cross_split_pair"]["jaccard"] < 0.9
