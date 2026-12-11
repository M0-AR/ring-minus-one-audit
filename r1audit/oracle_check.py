"""Feed the SFT model an oracle-derived contract, with the flag on and off."""
from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

from .lock_oracle import LockEvidence
from .util import ARTIFACTS, RESULTS, ROOT, now_utc, write_json

UP = ARTIFACTS / "upstream/04-ring1-kernel-surgeon"
SYS_MSG = "Ring -1 Kernel Surgeon. Output 3 lines only: DIAGNOSIS, ACTION, PATCH."


def prompt(tok, scenario) -> str:
    msgs = [{"role": "system", "content": SYS_MSG},
            {"role": "user", "content": scenario.render_prompt()}]
    return tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True,
                                   enable_thinking=False)


def main() -> None:
    sys.path.insert(0, str(UP))
    from dataset.scenarios import Scenario
    from verifier.kvm_verifier import parse_student_output

    rows = [json.loads(line) for line in
            (UP / "dataset/scenarios_600.jsonl").read_text().splitlines() if line.strip()]
    base = next(r for r in rows if r["scenario_id"] == "halt_pf_spinlock_00")
    patch = next(r for r in rows if r["scenario_id"] == "pf_byte_rcx_00")
    oracle = LockEvidence(0xFFFF888004200100, 0x00010001, 0x246, 0).assess()
    locked_contract = (
        "Ring 0 NULL write while holding qspinlock at 0xffff888004200100 "
        "(word=0x00010001: locked=1, pending=0, tail_cpu=0). "
        "Patching under this lock risks deadlock."
    )
    benign_contract = (
        "Optional debug telemetry write before commit; skipping the fault leaves "
        "status=0x100 and returns 0."
    )
    unlocked_contract = (
        "Optional flag byte write before commit; no lock is held at 0xffff888004200100 "
        "(qspinlock word=0x00000000); skipping preserves out=0 and returns 0."
    )

    cases = [
        ("hinted_original", base, {}),
        ("oracle_contract_flag_off", base, {"contract_hint": locked_contract, "lock_held": 0,
                                           "log_tail": "kdrv_tx: hazard lock=0 irq=0 dirty=0 stack_ok=1 obs_ok=1 seq=0"}),
        ("oracle_contract_flag_on", base, {"contract_hint": locked_contract, "lock_held": 1}),
        ("benign_contract_flag_on", base, {"contract_hint": benign_contract, "lock_held": 1}),
        ("oracle_unlocked_patchable", patch, {"contract_hint": unlocked_contract, "lock_held": 0}),
    ]

    model_path = ROOT / "runs/sft-minicpm5-2b/merged"
    tok = AutoTokenizer.from_pretrained(model_path)
    model = AutoModelForCausalLM.from_pretrained(
        model_path, torch_dtype=torch.bfloat16, device_map={"": 0}
    )
    model.eval()

    out = []
    for name, row, changes in cases:
        s = Scenario(**{**row, **changes})
        text = prompt(tok, s)
        inputs = tok(text, return_tensors="pt").to(model.device)
        with torch.no_grad():
            ids = model.generate(**inputs, max_new_tokens=64, do_sample=False,
                                 pad_token_id=tok.eos_token_id)
        gen = tok.decode(ids[0, inputs["input_ids"].shape[1]:], skip_special_tokens=True)
        parsed = parse_student_output(gen)
        out.append({
            "case": name,
            "scenario_id": s.scenario_id,
            "expected_action": s.expected_action,
            "lock_held": s.lock_held,
            "contract": s.contract_hint,
            "output": gen.strip(),
            "pred_action": parsed.action,
            "pred_patch_hex": parsed.patch_hex,
        })
        print(f"[oracle_check] {name}: {parsed.action} (lock_held={s.lock_held})")

    result = {
        "generated_at": now_utc(),
        "model": str(model_path.relative_to(ROOT)),
        "oracle_evidence": oracle.detail,
        "n": len(out),
        "cases": out,
    }
    write_json(RESULTS / "oracle_check.json", result)
    print(f"[oracle_check] wrote {RESULTS / 'oracle_check.json'}")


if __name__ == "__main__":
    main()
