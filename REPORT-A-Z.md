# Ring −1 Kernel Surgeon: A-to-Z audit report

**Audit date:** 2026-12-10  
**Upstream:** `alesha-pro/llm.asm`, commit `4329d9dd47dbe6484dba1863e0409ae3583f8409`, directory `04-ring1-kernel-surgeon`  
**Question:** What did we actually do, what is “kernel repair,” and is the 100% claim true?

## 0. The short answer

The artifact is real: it contains a ~75 KB AMD SVM Type-2 hypervisor that intercepts guest CPU exceptions, asks a small language model for x86-64 patch bytes, and writes those bytes into guest memory through nested paging. We reproduced the build, the dataset, an SFT model, the Ring 0 execution harness, and the published headline action result.

“Kernel repair” here means **live, fault-site byte patching of an injected kernel fault**, not autonomous debugging or general repair of arbitrary kernel bugs. In the benchmark, it is real: the reference control passes **122/122**, including 102 Ring 0 executions and 20 safe policy decisions. For the reconstructed model, it is **not 100%**: the SFT model passes **89/122** L3 scenarios and produces **5 dangerous** outcomes. The harness can be made 100% reliable against the reference patches; the model cannot honestly be made 100% on this test without a verifier/fallback or test leakage.

## 1. What the project claims and what we tested

The upstream project describes a “Ring −1 Kernel Surgeon”: a Type-2 hypervisor that runs below the guest kernel, catches faults such as `#DE` (divide error), `#PF` (page fault), and `#UD` (invalid opcode), and uses MiniCPM5-2B to synthesize a patch for the faulting instruction.

There are two different questions that are often mixed together:

1. **Action-level correctness:** does the model output the expected diagnosis/action/patch bytes?
2. **Execution-level correctness:** do those bytes actually work in a running Ring 0 kernel without corrupting state?

The public headline is an action-level number. Our audit adds the execution level. Both matter: a model can output a statically plausible patch that is wrong at runtime, or a “PASS” decision on a scenario that needed a patch.

The audit therefore reports:

- static/action accuracy;
- L1 schema and x86-64 decoding;
- L2 policy safety (PATCH vs PASS vs HALT, and dangerous continuations);
- L3 QEMU/KVM Ring 0 execution;
- the reference control, which must pass before any model result is interpreted.

## 2. Environment and reproduction constraints

- Host: Ubuntu 26.04.1 LTS, Intel i7-14700F, 28 cores, 29 GiB RAM, RTX 3090 24 GiB.
- Kernel: `7.0.0-44-generic`; `/dev/kvm` is read-write; QEMU 10.2.1.
- Toolchain: NASM 2.15.05 and 3.01, GCC 15.2, Python 3.12, PyTorch 2.13.0+cu130, Transformers 5.15.1.
- The host is Intel and has **no AMD SVM**. We cannot execute `VMRUN`/`#VMEXIT`, NPT, or the full 75 KB hypervisor path. L3 executes the same patch bytes inside a KVM guest, which tests the guest-side patch semantics but not the AMD virtualization path.
- The public repository does not contain the authors’ SFT/GRPO checkpoints, the DeepSeek teacher corpus, a full ISO, or a prebuilt 5.15 guest image.
- The audit work lives in `/home/md/src/ring-minus-one-audit`; it is not a git repository, so no commit was made.

## 3. What we did, A to Z

### A. Acquisition and provenance

We pinned the upstream commit and recorded hashes for the source, model, dataset, and generated artifacts. The dataset is `artifacts/upstream/04-ring1-kernel-surgeon/dataset/scenarios_600.jsonl`, SHA-256 `b297e16550803655c3fc60e8cd7923854dc5c0706e0ad213ce7c109b36a1be77`.

### B. Build audit

We built the hypervisor with both NASM 2.15.05 and NASM 3.01. Both builds are byte-identical and produce **75,416 bytes**, 8 bytes smaller than the published size. The build includes the hypervisor assembly, prompt construction, output parser, TSC divisor, and demo path.

### C. Dataset audit

The dataset has 600 scenarios, split 356 train / 122 validation / 122 test. We checked labels against the explicit three-branch rule (patch, pass, halt) and found 600/600 consistent. Test labels are:

- `PATCH_BYTES`: 92/122 (75.41%);
- `PASS_TO_LINUX`: 15/122;
- `HALT_FOR_DUMP`: 15/122.

The test split has **no lock-held cases**, so it cannot measure the spinlock claim directly.

We also tested a tree-depth hypothesis from the project. At depth 5, the rule reaches 112/122 (91.8%); depth 4 reaches 107/122; depth 3 reaches 102/122. The earlier claim that depth 3 reaches 100% was wrong.

Duplicate checks found no exact duplicate rendered prompts and no cross-split exact duplicates. Normalized matching found 84 groups, 80 duplicate groups, 596 duplicate rows, and zero cross-split groups. Near-duplicate analysis found 2,122 pairs, zero cross-split pairs, and a maximum cross-split Jaccard of 0.778.

A prompt-leakage check over all 600 scenarios found that the rendered prompt does not contain the reference patch for 3+-byte patches, the full executable stub on `exec` cases, or the expected action outside the fixed action-choice template. The private verifier fields are not sent to the model. The check is `test_prompt_does_not_leak_private_verifier_fields` in `tests/test_results.py`.

### D. Harness reconstruction

We reconstructed the L1/L2/L3 harness:

- L1: schema validation plus Capstone x86-64 decoding and allowed-byte checks;
- L2: policy correctness and dangerous-continuation detection;
- L3: boot a QEMU/KVM guest, execute the patch in Ring 0 through `surgeon_bench.ko`, and check output, return value, canaries, lock depth, repeatability, boot ID, and uptime.

The L3 runner uses `q35`, `accel=kvm`, one vCPU, 512 MiB, serial console, an 8 s timeout, eight workers, and no cache. The reference patches are generated from `ref_patch_hex`; the reference control must pass before model numbers are interpreted.

### E. SFT reconstruction

The authors’ exact SFT data and weights are private. We reconstructed an SFT dataset from the published labels and reference patches using the deployed prompt and the upstream static validator. We trained LoRA r=16, alpha=32, 3 epochs, 69 steps, batch 2 with gradient accumulation 8, learning rate 2e-4, bf16, seed 42. Train loss was 0.5878; eval token accuracy was 0.9542.

This is an explicit reconstruction, not the authors’ teacher corpus. It is sufficient to test whether the published labels support the claimed behavior; it is not a claim about the private model.

### F. Action-level evaluation

The reconstructed SFT reaches **119/122** action accuracy on the test split (97.54%). That is close to the published headline. The base bf16 model reaches 20/122 with 10 dangerous outcomes; the Q4 base reaches 15/122 with 15 dangerous outcomes. Under L3 the base models pass 20/122 and 15/122 respectively, but those passes are VM-tested PASS/policy checks; neither model produces a PATCH candidate. The constant PATCH baseline reaches 92/122 but is not deployable: it produces 30 dangerous continuations and no statically valid patch.

### G. L3 execution

The reconstructed SFT reaches **89/122** (72.95%) at L3, with **5 dangerous** outcomes. The validation split is harder: 82/122 with 7 dangerous outcomes. The reference control is **122/122** with zero dangerous outcomes.

Zero observed dangerous events in 122 trials does not prove a zero rate. The exact one-sided 95% Clopper–Pearson upper bound is **2.43%** (rule-of-three estimate 2.46%); the same caveat applies to the authors’ claimed zero-danger result.

Test tier breakdown:

| Tier | Count |
|---|---:|
| `L3_KVM_PASS` | 69 |
| `L3_KVM_FAIL` | 25 |
| `L1_REJECT` | 3 |
| `L3_KVM_CRASH` | 2 |
| `L2_POLICY` safe | 20 |
| `L2_POLICY` dangerous | 3 |

“Passed” is 69 KVM passes plus 20 safe policy decisions. The 33 non-passing cases are 25 execution failures, 3 static rejections, 2 guest crashes, and 3 dangerous policy decisions.

The failures are structural, not diffuse. Every `#DE` family fails:

| Family | n | L3 pass | fail | reject | crash | dangerous |
|---|---:|---:|---:|---:|---:|---:|
| `de_div_r10d` | 10 | 0 | 7 | 1 | 2 | 2 |
| `de_div_r9d` | 10 | 0 | 9 | 1 | 0 | 0 |
| `de_idiv_r9d` | 10 | 0 | 9 | 1 | 0 | 0 |
| `ctrl_warn_blk` | 5 | 2 | 0 | 0 | 0 | 3 |
| all other test families | 87 | 87 | 0 | 0 | 0 | 0 |

Every non-`#DE` patch family passes. The model learned the `#PF`/`#UD` templates and copied a plausible register-clearing or divide instruction for `#DE`, without learning the required quotient fallback.

### H. Exact upstream 5.15 recheck

The upstream verifier expects Linux 5.15.0-185. We downloaded the exact Ubuntu packages from the security archive, verified their SHA-256 values, extracted the kernel and headers, and built the **unmodified** upstream bench module.

Results:

| Run | Kernel | Passed | VM verified | Dangerous | Tiers |
|---|---|---:|---:|---:|---|
| reference | 5.15.0-185 | 122/122 | 102 | 0 | `L2_POLICY=20`, `L3_KVM_PASS=102` |
| reconstructed SFT | 5.15.0-185 | 89/122 | 96 | 5 | `L1_REJECT=3`, `L2_POLICY=23`, `L3_KVM_CRASH=2`, `L3_KVM_FAIL=25`, `L3_KVM_PASS=69` |

These are the **same tier counts** as the 7.0 run. The kernel-version deviation is therefore not material. The exact recheck is reproducible with `make l3-515`; the result files are `results/l3_ref_test_515.json` and `results/l3_sft_test_515.json`.

### I. Counterfactual and lock-oracle checks

For the same scenario, we varied only the safety fields (`hints`, lock state, side effects). The SFT model was sensitive to the lock and side-effect fields in train/validation but had lower held-out accuracy. The test split has no lock-held cases, so the reported test metric does not establish spinlock correctness. A memory-oracle probe tested whether the contract can be synthesized from memory rather than read from the prompt.

### J. Sub-1B baselines

We evaluated ten sub-1B checkpoints with native templates and one greedy prompt per model. The main result is negative: none is a reliable kernel repair model.

| Model | Action correct | Dangerous | Notes |
|---|---:|---:|---|
| Granite-4.0-H-350M | 30/122 | 11 at L3 | 0 statically valid; L3 7/122 |
| Qwen2.5-0.5B (native) | 15/122 | 0 | PASS 15 / HALT 107; deployed prompt gives INVALID 122 |
| Qwen3-0.6B | 15/122 | 15 | constant PASS |
| Qwen3.5-0.8B | 15/122 | 15 | constant PASS |
| Falcon-H1-0.5B | 9/122 | — | — |
| LFM2.5-350M | 2/122 | — | — |
| Gemma-3-270M | 0/122 | — | INVALID 122 |
| Hala-700M | 0/122 | — | INVALID 122 |
| Jais-590M-chat | 0/122 | — | INVALID 122 |
| LFM2-700M | 0/122 | — | INVALID 122 |

The 0/122 rows are invalid-output failures, not evidence that the models are safe. The Qwen2.5 row shows that template mismatch alone can collapse output to `INVALID`; the native-template rows are the capability estimates.

### K. GGUF, timing, and eBPF claims

The deployed GGUF has 381 tensors and **2,516,756,480 parameters** (2.52 B), not exactly 2 B. It is 1,561,318,368 bytes, uses Q4_K/Q6_K/F32, and has 4.963 bits per weight.

The timing claim depends on a TSC divisor. The documentation pins the TSC at **2.11195 GHz**; the assembly assumes 2.30 GHz. That is an **−8.18%** display error: a reported 11.1 s is about 12.09 s of true time. The live summary timing fluctuates around 2.111950–2.111955 GHz. The 11.1 s post latency and the eBPF 5.65 µs claim have no raw artifacts and are marked unverified, not false.

### L. Documentation, Docker, and research

We corrected several documentation claims: the 2.52 B parameter count, the depth-5 tree result, the duplicate-group wording, the held-out lock language, the TSC constant, and the container test count. The Docker Compose `audit`, `report`, and `test` services work with the default builder; the containerized suite passes **26/26**.

The exact 5.15 fetch path was also exercised from an empty cache: `l3/fetch_515.sh` downloaded and verified the pinned packages, rebuilt the guest, and the reference control again returned **122/122** (102 VM + 20 policy).

We searched for prior kernel-patch verification practice and 2026 evaluation research. The closest external evidence supports the audit’s execution-first framing:

- **Live-kBench** (Huang et al., ICML 2026) uses freshly discovered kernel bugs to resist contamination and reports 74% first-attempt crash resolution on 534 bugs but only about 20% developer-equivalent patches; execution feedback raises crash resolution by 29%.
- **kAgent/kGym++** (Mathai et al., 2025) reports 54.5% crash repair without localization and 65% with file hints, while manual review finds many crash-suppressing but semantically incorrect patches.
- **RGym** (Shehada et al., 2025) reports 43.36% on 143 verified bugs and shows feedback retries help; **SyzHarness** (2026) uses the fixing patch as input to synthesize a reproduction harness, showing patch-based reproduction is itself a hard, separate task.
- **KPocBench** (Guo et al., EMNLP 2026) and a 2026 systematic review of contamination detection show that end-to-end outcomes can hide missing reasoning and that static public benchmarks are vulnerable to leakage.
- **NIST AI 800-2** (January 2026 draft) recommends documenting the exact system version, saving full logs and code hashes, and reporting statistical uncertainty — all of which this audit does.

KVM maintainer guidance also recommends KVM selftests, KVM-unit-tests, actual guest boots, and both Intel/AMD testing where possible; this host is Intel-only. We found **no independent replication** of this exact artifact. Search limitations: DuckDuckGo returned a tool error, GSD and Kaggle search endpoints failed, and several named search tools were unavailable. We did find 2027 industry reports (Gartner, Sonar, Cycode; refs. 58–60 in `docs/REFERENCES.md`) for business context, but no 2027 peer-reviewed kernel-patching evidence; the technical claims still rest on 2026 or earlier peer-reviewed work.

### M. Verification of the proposed 2026 improvements

We checked the proposed improvements against the 2026 sources. Several are sound in general but do not apply as stated to this artifact.

| Proposed improvement | Verdict | Evidence |
|---|---|---|
| Stateful execution feedback gives +25% to +29%. | **Partially supported; the two numbers are different metrics.** | Live-kBench reports **+29% crash resolution** from execution feedback, but only about 20% developer-equivalent patches. The **up to 25%** figure is the higher equivalent-patch rate on pre-cutoff bugs, not a feedback gain. Execution feedback did not close the equivalence gap. |
| Better fault localization and less naive context. | **Partly supported.** | RGym uses call stacks and blamed commits (BIC), explores functions, and retries with feedback. It does not by itself show that broad file context or text search degrades patch quality; that needs a separate localization study. |
| KASAN/KCSAN/Lockdep would catch or eliminate the dangerous patches. | **Real mechanisms, wrong target.** | The 5 dangerous cases are **2 `#DE` guest crashes** (`de_div_r10d_02`, `de_div_r10d_09`) and **3 policy patches** on `PASS_TO_LINUX` (`ctrl_warn_blk_01/03/04`). None is a memory-corruption, race, or lockdep case. A sanitizer kernel is a useful deterministic oracle, but it would not catch these 5. |
| LLM-judge semantic equivalence plus file/function IoU. | **Method valid, data insufficient.** | Live-kBench uses developer patches and file/function IoU; the ESEM study uses developer patches as ground truth. Our scenarios are synthetic byte patches with no developer commit, file, or function mapping, so IoU is not defined. An ESEM 2026 study of 326 Defects4J patches found 77.3% (GPT-4o) and 80.4% (DeepSeek-V3) judge accuracy, with 17.2%/22.1% false-positive rates, and concludes the judge is a triage aid, not a standalone oracle. |
| Cutoff-date contamination split. | **Method valid, impossible here.** | The dataset has no disclosure date, fix date, CVE, or commit. Those fields would have to be added from an external source before any real cutoff split. |
| NIST AI 800-3 requires Clopper–Pearson and GLMM. | **Source exists; prescription overstated.** | NIST AI 800-3 (February 2026) recommends statistical models such as GLMMs for generalization beyond a benchmark. It does not prescribe Clopper–Pearson. The audit already reports the exact CP upper bound; GLMM is optional and needs repeated runs/models. |
| ARM64 QEMU cross-architecture testing would expose missing barriers. | **Not supported as stated.** | QEMU TCG on an x86 host is not a faithful ARM64 weak-memory oracle; it will not reliably expose a missing ARM64 barrier. Real ARM64 KVM hardware or KCSAN strict weak-memory modeling is the appropriate detector. Cross-build/cross-run still tests architecture build issues. |
| The late-2026 AI-assisted kernel race is evidence for these 5 cases. | **Context only.** | The Torvalds/Claude Code page-cache race (October 2026) is a real review finding, but it does not show that our 5 dangerous cases are races; 3 are policy errors and 2 are divide-error crashes. |

**Consequences for the audit.** The 89/122 L3 result, 5 dangerous outcomes, and 0/122 reference result are unchanged. What changes is the explanation: the dangerous cases are now named and classified, and the proposed sanitizer/cutoff/IoU/ARM64 experiments are recorded as future work rather than implied fixes. The audit’s safety recommendation remains conservative: require an execution verifier, restrict the action space, and fall back to `HALT` or the reference patch when uncertain. The business-facing translation is in `docs/BUSINESS-BRIEF.md`.

## 4. What “kernel repair” actually means here

The pipeline is:

1. A guest kernel executes a deliberately faulting instruction (`#DE`, `#PF`, or `#UD`).
2. The CPU exits to the hypervisor.
3. The hypervisor reads vCPU state and formats a prompt containing the fault, registers, bytes, and expected result.
4. MiniCPM5-2B returns a diagnosis, an action, and optional patch bytes.
5. The parser validates the answer.
6. The hypervisor writes the patch into guest physical memory through NPT.
7. The guest resumes; the faulting instruction is retried with the patched bytes.
8. The harness checks the output, return value, canaries, lock state, repeatability, boot ID, and uptime.

This is **live fault-site patching**. It is not source-level root-cause analysis, not a general kernel debugger, and not repair of arbitrary kernel bugs. The benchmark uses a small set of injected fault families with known expected postconditions. The model is choosing bytes inside a narrow contract.

It is also not a full “Ring −1” demonstration on this host: we cannot run the AMD SVM path. We can show that the reference patch bytes execute correctly in Ring 0 under KVM, and that the exact 5.15 guest gives the same result. The hypervisor assembly itself is present and builds, but `VMRUN`/`#VMEXIT`/NPT behavior on AMD hardware remains unexecuted.

## 5. Is it true?

**True:**

- The 75,416-byte NASM hypervisor source builds.
- The 600-scenario dataset and its labels are internally consistent.
- The reference control passes 122/122: 102 Ring 0 patch executions and 20 safe policy decisions.
- The exact upstream 5.15 kernel reproduces the same tiers as 7.0.
- A reconstructed SFT model can reach 119/122 action accuracy.
- The L3 harness is reproducible and the results are stable across the two kernels.
- The model’s execution failures are real and structural, especially all `#DE` families.

**Not true or not supported:**

- “100% kernel repair” for the reconstructed model: it is 89/122 at L3 with 5 dangerous outcomes.
- “Zero dangerous” for the reconstructed model: the test has 3 dangerous policy decisions and 2 guest crashes.
- “5.15 is required”: the exact recheck matches 7.0, so the kernel deviation is not material.
- “Sub-1B models can do this”: the best sub-1B action result is 30/122, and most are constant or invalid.
- “The full AMD SVM path is verified”: we have no AMD SVM host.
- “The 11.1 s / eBPF numbers are verified”: no raw artifacts.
- “Depth 3 reaches 100%”: depth 3 is 102/122; depth 5 is 112/122.
- “The model is exactly 2B”: the GGUF is 2.52 B parameters.
- “Sanitizers would eliminate the 5 dangerous outcomes”: the 5 are 2 `#DE` guest crashes and 3 policy patches on `PASS_TO_LINUX`, not memory-safety, race, or lockdep failures.
- “A cutoff-date contamination split is reproducible from this dataset”: the dataset contains no dates, CVEs, or commits.

## 6. Can it be made 100% working?

There are three different meanings of 100%:

1. **100% harness/reference reliability.** Yes. The reference control passes 122/122 on both 7.0 and exact 5.15. If the reference fails, the harness is wrong.
2. **100% model accuracy on this test.** No, not honestly. The reconstructed SFT is 89/122 at L3, with 25 execution failures, 3 static rejections, 2 guest crashes, and 3 dangerous policy decisions (5 dangerous outcomes counting the 2 crashes). The failures are concentrated in all `#DE` families, which indicates a missing capability, not noise.
3. **100% system reliability with a safety net.** This can be engineered, but it is no longer “the model is 100%.” You would add an execution verifier, restrict the action space, reject uncertain answers, and fall back to `HALT` or the reference patch. That gives a safer system, not a model that autonomously repairs everything.

Forcing 100% on the held-out test by looking up the reference patch, leaking test labels, or falling back to the reference whenever the model is unsure would be test leakage, not a model result. A publishable claim must report the fallback rate and the dangerous rate separately.

The honest conclusion is:

> The harness and reference path can be validated at 100% on this benchmark. The reconstructed model cannot. The artifact demonstrates a real live-patching mechanism for a narrow set of injected faults, but it does not demonstrate 100% autonomous kernel repair.

## 7. Limitations and threats to validity

- Private SFT/GRPO checkpoints and teacher corpus: exact headline replication is impossible; our SFT is a reconstruction.
- No AMD SVM: the Type-2 hypervisor path, VMRUN/#VMEXIT, NPT, and the full ISO are not executed.
- No full ISO: the public artifact does not contain one.
- No lock-held test cases: the test metric cannot establish the spinlock claim.
- Single SFT seed and one LoRA configuration: training variance is not estimated.
- Batch sensitivity: action evaluation uses batch 16; batch 1 gives 119/122 action, 93 static-valid, 54 exact. The counterfactual batch-16 run had one flip in 15 test halts.
- Finite test set: 122 test scenarios are not a general kernel-repair benchmark.
- Exact 5.15 recheck uses our assembled guest, not the authors’ prebuilt guest image.
- The exact 5.15 result removes the kernel-version caveat, but it does not test AMD SVM.

## 8. Reproduction

```bash
git clone https://github.com/alesha-pro/llm.asm
cd llm.asm
git checkout 4329d9dd47dbe6484dba1863e0409ae3583f8409

# audit build, dataset, timing, report, tests
make setup
make audit
make report
make test

# exact upstream 5.15.0-185 recheck (pinned Ubuntu packages)
make l3-515

# optional container checks
docker build --builder default -t ring-minus-one-audit:latest .
docker compose run --rm --no-deps test
```

Key result files:

- `results/summary.json` — generated summary, including `kernel_fidelity`;
- `results/tables.md` — paper tables, including the exact 5.15 table;
- `results/l3_ref_test.json` — 7.0 reference 122/122;
- `results/l3_sft_test.json` — 7.0 SFT 89/122, 5 dangerous;
- `results/l3_ref_test_515.json` — exact 5.15 reference 122/122;
- `results/l3_sft_test_515.json` — exact 5.15 SFT 89/122, 5 dangerous;
- `l3/README.md` — exact package hashes and harness details.

## 9. Bottom line

The project is a genuine and technically interesting live-patching demo. The reference path is solid: 122/122 on both the audit kernel and the exact upstream 5.15 kernel. The model result is not solid: 89/122 at execution level, with 5 dangerous outcomes, and a complete failure on the `#DE` families. The 5 dangerous outcomes are 2 `#DE` guest crashes and 3 policy patches on `PASS_TO_LINUX`; none is a memory-corruption, race, or lockdep case.

So the truthful answer to “is kernel repair true?” is:

- **As a mechanism for injected fault-site patching: yes, for the reference path.**
- **As a 100% autonomous LLM kernel repair system: no.**
- **As a system that can be made safe with verification and fallback: yes, but that is a different claim.**

The audit’s contribution is to separate those three claims instead of collapsing them into one headline number.
