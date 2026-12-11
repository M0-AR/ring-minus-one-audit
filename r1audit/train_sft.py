"""Reproduce the reconstructed SFT run with TRL."""
from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

import torch
import yaml
from datasets import load_dataset
from peft import LoraConfig
from transformers import AutoModelForCausalLM, AutoTokenizer
from trl import SFTConfig, SFTTrainer

from .util import ROOT, now_utc, write_json


def resolve(value: str) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else ROOT / path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "config/sft_local.yaml"))
    ap.add_argument("--max-steps", type=int, default=-1)
    args = ap.parse_args()
    cfg = yaml.safe_load(Path(args.config).read_text())
    os.environ.setdefault("CUDA_VISIBLE_DEVICES", str(cfg.get("cuda_visible_devices", "0")))

    model_path = resolve(cfg["model_name_or_path"])
    train_file = resolve(cfg["train_file"])
    val_file = resolve(cfg["val_file"])
    out = resolve(cfg["output_dir"])
    lora_dir = out / "final_lora"
    merged_dir = out / "merged"
    out.mkdir(parents=True, exist_ok=True)

    tok = AutoTokenizer.from_pretrained(str(model_path), trust_remote_code=True)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    tok.padding_side = "right"

    model = AutoModelForCausalLM.from_pretrained(
        str(model_path), dtype=torch.bfloat16, trust_remote_code=True,
        device_map={"": 0},
    )
    model.config.use_cache = False

    data = load_dataset("json", data_files={
        "train": str(train_file), "validation": str(val_file),
    })
    lora = cfg["lora"]
    peft_config = LoraConfig(
        r=lora["r"], lora_alpha=lora["lora_alpha"],
        lora_dropout=lora["lora_dropout"], target_modules=lora["target_modules"],
        bias="none", task_type="CAUSAL_LM",
    )
    sft = SFTConfig(
        output_dir=str(out),
        max_length=cfg["max_seq_length"],
        num_train_epochs=cfg["num_train_epochs"],
        max_steps=args.max_steps,
        per_device_train_batch_size=cfg["per_device_train_batch_size"],
        per_device_eval_batch_size=cfg["per_device_eval_batch_size"],
        gradient_accumulation_steps=cfg["gradient_accumulation_steps"],
        learning_rate=float(cfg["learning_rate"]),
        lr_scheduler_type=cfg["lr_scheduler_type"],
        warmup_steps=5,
        weight_decay=cfg["weight_decay"],
        logging_steps=cfg["logging_steps"],
        eval_strategy="steps",
        eval_steps=cfg["eval_steps"],
        save_strategy="epoch",
        save_steps=cfg["save_steps"],
        save_total_limit=3,
        bf16=cfg["bf16"],
        gradient_checkpointing=cfg["gradient_checkpointing"],
        optim="adamw_torch_fused",
        max_grad_norm=1.0,
        seed=cfg["seed"],
        data_seed=cfg["seed"],
        report_to=[],
        completion_only_loss=False,
        assistant_only_loss=False,
        packing=False,
    )
    trainer = SFTTrainer(
        model=model, args=sft, train_dataset=data["train"],
        eval_dataset=data["validation"], processing_class=tok,
        peft_config=peft_config,
    )
    t0 = time.time()
    trainer.train()
    elapsed = time.time() - t0
    trainer.save_model(str(lora_dir))
    merged = trainer.model.merge_and_unload()
    merged.save_pretrained(str(merged_dir))
    tok.save_pretrained(str(merged_dir))
    train_loss = next(
        (x["train_loss"] for x in reversed(trainer.state.log_history) if "train_loss" in x),
        None,
    )
    summary = {
        "generated_at": now_utc(),
        "train_loss": train_loss,
        "global_step": trainer.state.global_step,
        "elapsed_s": round(elapsed, 1),
        "lora_dir": str(lora_dir),
        "merged_dir": str(merged_dir),
    }
    write_json(out / "sft_summary.json", summary)
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
