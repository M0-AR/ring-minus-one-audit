# Limitations and threats to validity

The audit’s claims are bounded by what the public artifact and host permit. This
file lists the boundaries explicitly; `README.md` summarizes them.

## 1. Private checkpoints and teacher data

The upstream repository does not publish:

- the SFT checkpoint;
- the GRPO checkpoint;
- the DeepSeek teacher outputs under `runs/latest_dataset_600/`;
- reward rollouts, training logs, or seeds;
- the exact evaluation environment.

The audit reconstructs an SFT model from published labels and reference patches.
It reaches the headline action number (119/122) but not the headline L3 number
(89/122). The 89/122 result is evidence about the **public artifact and labels**,
not a measurement of the authors’ private weights. The authors’ 117/119 and
zero-danger numbers remain unverified, not disproven.

## 2. No AMD SVM host

The host is an Intel i7-14700F with KVM but no AMD-V. The audit cannot execute:

- VMRUN/#VMEXIT;
- nested paging (NPT) and the hypervisor’s memory access path;
- the 75 KB assembly `vmrun` loop;
- the full ISO demo.

The L3 verifier runs the same patch bytes inside a KVM guest. It tests patch
semantics and guest postconditions; it does not test the Type-2 hypervisor’s
execution model. Claims about “Ring −1” privileges or hypervisor overhead are
outside the L3 result.

## 3. Kernel version

The tracked L3 results use Linux 7.0.0-44-generic. To test whether that deviation
matters, the audit also ran an exact upstream recheck on Ubuntu 5.15.0-185.195
with the unmodified upstream bench module (`make l3-515`). The recheck gives the
same tiers as 7.0: reference 122/122, reconstructed SFT 89/122 with 5 dangerous,
`L3_KVM_PASS=69`, `L3_KVM_FAIL=25`, `L1_REJECT=3`, `L3_KVM_CRASH=2`,
`L2_POLICY=23`. The kernel-version deviation is therefore not material to the
reported conclusions. Residual risk is limited to a model patch that behaves
differently only on 5.15; the observed failure families are arithmetic
(`div`/`idiv`), which are not plausibly 7.0-only. Artifacts:
`results/l3_ref_test_515.json` and `results/l3_sft_test_515.json`.

## 4. Harness changes

The tracked 7.0 module differs from upstream in three places:

1. kprobe lookup of `set_memory_rw`;
2. a call to make the executable slot writable before copying patch bytes;
3. `OBJECT_FILES_NON_STANDARD` to build on 7.0.

These affect patch installation, not scenario construction, fault injection, or
postcondition checks. The exact 5.15 recheck uses the original module and removes
all three changes, so the reference control there tests the unmodified harness.
The tracked source is in `l3/bench_mod/surgeon_bench.c`; `l3/README.md` documents
the diff.

## 5. Test split has zero lock cases

The test split has 15 halts, but none has `lock_held=1`:

| Split | lock_held=1 | halt n |
|---|---:|---:|
| train | 20 | 45 |
| val | 5 | 15 |
| test | 0 | 15 |

The headline 119/122 test result cannot measure lock-aware behavior. The
counterfactual uses train/val lock cases and held-out test halts; it is a
behavioral probe, not the reported test metric. A reader should not infer that the
test number validates the spinlock story.

## 6. Batch sensitivity

The primary action evaluation uses batch 16 (upstream default). Greedy decoding is
not guaranteed bitwise batch-invariant across hardware and kernels. Observations:

- bs=1 SFT test action: 119/122; static-valid 93/95; exact 54;
- bs=16 SFT test action: 119/122; static-valid 92/95;
- bs=16 counterfactual test halts: 14/15 hinted HALT;
- bs=1 counterfactual test halts: 15/15 hinted HALT.

The primary counterfactual is batch 1, and the bs=16 deviation is reported rather
than hidden. The direction of the contract effect is unchanged across batches; the
exact count of one cell is sensitive.

## 7. One SFT seed

The reconstruction uses seed 42 and one LoRA configuration. The audit does not
estimate training variance. This matters for the exact 89/122 L3 count; it does
not explain the three completely failing `#DE` families or the 5 dangerous cases.
A multi-seed study is future work.

## 8. Action metric vs execution metric

The upstream table’s “correct” is action matching, not verifier execution. The
audit reproduces action accuracy and adds L3. Static validity is not semantic
correctness: `41 31 c0` (`xor r8d,eax`) and `41 f7 f2` (`div r10d`) pass length and
disassembly checks but fail or crash at runtime. Any future claim should state
which metric is being reported.

## 9. Q4_K_M artifact

The deployed GGUF is Q4_K_M; the upstream base row is bf16. The audit measures
both:

- bf16 base: 20/122, dangerous 10;
- Q4 base: 15/122, dangerous 15.

Quantization costs five correct actions and adds five dangerous ones on this
split. The comparison is descriptive; n=122 and the intervals overlap in part.

## 10. Timing claim

`hv/surgeon.c` divides the TSC delta by a hard-coded `2300000`. The audit host’s
invariant TSC is 2.11195 GHz, so displayed time is 8.18% low on this host. The
11.1 s display is a post, not a repo benchmark. Without an AMD SVM host, the
audit cannot verify the original measurement; it can only show that the conversion
is non-portable.

## 11. eBPF adjacent claim

The top-level README claims an INT8 RNN eBPF program at 5.65 µs median / 12.25 µs
p99 over 10,000 UDP `connect()` calls. `05-ebpf-jev/ml/out/eval_metrics.json`
confirms 500/500 parity and 21,280 bytes; the audit found no raw 10,000-call
latency log. This is outside the Ring −1 audit and is marked “not independently
verified,” not false.

## 12. Scope of “market data”

The task brief’s “market data/live data” instruction is interpreted as live public
software artifacts: commits, hashes, model cards, dates. The audit uses no
financial market data and makes no financial claim. A financial-data study would
be a different project; it should not be inferred from this repository.

## 13. Sub-1B extension and template sensitivity

The ten sub-1B checkpoints (eleven rows including the deployed-prompt control) are an exploratory sweep, not a controlled ablation:

- each model uses its own native chat template, so prompt formatting differs;
  the Qwen2.5-0.5B-Instruct deployed-prompt control produces `INVALID` on all 122
  rows, showing that template mismatch alone can erase apparent capability;
- most sub-1B weights are Q4_K_M; MiniCPM is the only model with a controlled
  bf16-vs-Q4 pair, so cross-model differences mix quantization and architecture;
- each model receives one greedy prompt (max 64 new tokens), not a paraphrase or
  seed sweep;
- action accuracy is reported unless L3 is stated; only Granite, Q4 MiniCPM, and
  bf16 MiniCPM received L3;
- the constant-PATCH policy is an action-only baseline, not a deployable policy;
- the `qwen3-06b-base` tag is a historical filename; the checkpoint is
  `Qwen3-0.6B` (instruction-tuned), displayed as such;
- n=122 is one held-out split; exact McNemar p-values are unadjusted for the ten
  exploratory comparisons, and no multi-seed variance is estimated;
- the ten models do not include a GRPO-tuned sub-1B model, so the comparison
  cannot separate scale from post-training.

## 14. Proposed 2026 improvements that are not implemented

The audit did not run a sanitizer kernel, an ARM64 KVM guest, a cutoff-date
split, or an LLM-judge equivalence study. Those are separate experiments, not
small analysis changes:

- **Sanitizers.** KASAN/KCSAN/Lockdep are run-time oracles, not static patch
  filters. The 5 dangerous cases are 2 `#DE` guest crashes and 3 policy patches
  on `PASS_TO_LINUX`; none is a memory-corruption, race, or lockdep failure.
  Eliminating those 5 requires fixing the model’s arithmetic behavior and its
  action policy, not adding a sanitizer to the current kernel.
- **Cutoff split.** `scenarios_600.jsonl` has no disclosure date, fix date, CVE,
  or commit. A real split needs those fields from an external source.
- **File/function IoU and LLM-judge equivalence.** The scenarios are synthetic
  byte patches, not developer commits with file/function metadata. IoU is not
  defined, and an LLM judge is a triage aid rather than a standalone oracle.
- **ARM64/QEMU.** QEMU TCG on an x86 host is not a faithful ARM64 weak-memory oracle
  and will not reliably expose a missing ARM64 barrier. A real test needs ARM64 KVM
  hardware or KCSAN strict weak-memory modeling.
- **GLMM.** NIST AI 800-3 recommends statistical models for generalization; it
  does not require GLMM for this audit. The exact Clopper–Pearson bound is
  already reported, and a GLMM would need repeated runs or multiple models.

External evidence is consistent with these caveats: prompt/template sensitivity
and quantization artifacts are documented for small instruction-tuned models, and
an independent Intel VMX port reports a similar action-vs-safety gap for a
MiniCPM5-1B SFT/GRPO experiment. Those results are corroboration, not replication
of the private weights.

## 15. What would change the conclusions

- Publishing the authors’ SFT/GRPO checkpoints and teacher corpus would allow a
  direct 119/zero-danger replication.
- Running on an AMD SVM host would test VMRUN/#VMEXIT, NPT, and the full ISO.
- A test split containing lock-held cases would make the test metric relevant to
  the spinlock claim.
- Multi-seed SFT and GRPO runs would quantify training variance.
- An in-guest lock oracle with `held_locks` provenance would test whether the
  contract can be synthesized from memory, not just read from the prompt.
- A cross-template, cross-quantization sub-1B study with L3 for every row would
  turn the descriptive sweep into a controlled comparison.

Until then, the audit’s conclusion is conditional: the public artifact builds and
reproduces the base number, but its headline action metric does not establish
execution correctness or lock-aware reasoning.
