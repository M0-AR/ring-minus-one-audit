# References and source map

All URLs were checked on 2026-12-10; vendor reports that block automated access
are marked. Repository and model hashes are pinned in `config/study.json`; this
list records the sources used to interpret the artifact.

## Primary artifact

1. A. Pro et al., `llm.asm`, commit `4329d9dd47dbe6484dba1863e0409ae3583f8409`
   (2026-12-06), MIT.
   <https://github.com/alesha-pro/llm.asm/tree/4329d9dd47dbe6484dba1863e0409ae3583f8409/04-ring1-kernel-surgeon>
2. `04-ring1-kernel-surgeon/hv/surgeon.c` — Type-2 hypervisor, prompt, output
   parser, TSC divisor, and no-hint path.
3. `04-ring1-kernel-surgeon/dataset/scenarios_600.jsonl` — 600 scenarios; SHA-256
   in §2 of `README.md`.
4. `04-ring1-kernel-surgeon/verifier/kvm_verifier.py` — L1/L2/L3 verifier and
   `static_validate_patch`.
5. `04-ring1-kernel-surgeon/guest/bench_mod/surgeon_bench.c` — guest patch
   installation; adapted copy in `l3/bench_mod/`.
6. `04-ring1-kernel-surgeon/scripts/build_verifier_initramfs.sh` — initramfs
   builder used by the L3 harness.
7. `04-ring1-kernel-surgeon/runs/latest_dataset_600/` — referenced by upstream but
   absent; the audit reconstructs it (see `docs/METHOD.md` §5.3).

## Models

8. `openbmb/MiniCPM5-2B` model card (Apache-2.0).
   <https://huggingface.co/openbmb/MiniCPM5-2B>
9. `openbmb/MiniCPM5-2B-GGUF`, `MiniCPM5-2B-Q4_K_M.gguf`.
   <https://huggingface.co/openbmb/MiniCPM5-2B-GGUF>
10. GGUF specification.
    <https://github.com/ggml-org/ggml/blob/master/docs/gguf.md>
11. llama.cpp server documentation (for `llama-server`).
    <https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md>

## Architecture and kernel behavior

12. AMD, *AMD64 Architecture Programmer’s Manual, Volume 2: System Programming*
    (SVM, VMRUN, #VMEXIT, NPT).
    <https://www.amd.com/system/files/TechDocs/24593.pdf>
13. Linux kernel, x86 exception tables.
    <https://docs.kernel.org/arch/x86/exception-tables.html>
14. Linux kernel, `panic_on_oops` and `oops=panic`.
    <https://docs.kernel.org/admin-guide/sysctl/kernel.html>
15. Linux kernel livepatch (text patching constraints).
    <https://docs.kernel.org/livepatch/livepatch.html>
16. Linux kernel kprobes (used to resolve `set_memory_rw` in the harness).
    <https://docs.kernel.org/trace/kprobes.html>
17. Linux kernel BPF documentation (for the adjacent eBPF claim).
    <https://docs.kernel.org/bpf/>
18. Linux KVM nested virtualization.
    <https://docs.kernel.org/virt/kvm/x86/nested-vmx.html>
19. QEMU system invocation documentation.
    <https://www.qemu.org/docs/master/system/invocation.html>

## Training and statistics

20. DeepSeekMath: Pushing the Limits of Mathematical Reasoning in Open Language
    Models (GRPO), arXiv:2402.03300.
    <https://arxiv.org/abs/2402.03300>
21. TRL SFT/GRPO trainers.
    <https://huggingface.co/docs/trl>
22. PEFT LoRA documentation.
    <https://huggingface.co/docs/peft>
23. Wilson score interval; Clopper–Pearson exact interval. Standard binomial
    confidence-interval methods; implementations are in `r1audit/util.py` and
    `scipy.stats.binomtest`.

## Evaluation methodology, baselines, and templates

24. NIST AI 800-2, *Practices for Automated Benchmark Evaluations of Language
    Models*, initial public draft, January 2026.
    <https://doi.org/10.6028/NIST.AI.800-2.ipd>
25. Q. McNemar, “Note on the sampling error of the difference between correlated
    proportions or percentages,” *Psychometrika* 12(2):153–157, 1947.
    <https://doi.org/10.1007/BF02295996>
26. T. G. Dietterich, “Approximate statistical tests for comparing supervised
    classification learning algorithms,” *Neural Computation* 10(7):1895–1923,
    1998. <https://doi.org/10.1162/089976698300017197>
27. O. Rainio, J. Teuho, R. Klén, “Evaluation metrics and statistical tests for
    machine learning,” *Scientific Reports* 14:4686, 2024.
    <https://doi.org/10.1038/s41598-024-56706-x>
28. University of Edinburgh, *A comparison of model evaluation methods*, 2026.
    <https://homepages.inf.ed.ac.uk/ckiw/postscript/compare_models_120326.pdf>
29. Hugging Face, “Chat templates: an end to the silent performance killer.”
    <https://huggingface.co/blog/chat-templates>
30. D. Furman, “Evaluations with chat formats,” 2024.
    <https://huggingface.co/blog/dfurman/evaluations-with-chat-formats>
31. *Measurement artifacts in trustworthiness evaluations of quantized small
    language models*, arXiv:2611.32848.
    <https://arxiv.org/abs/2611.32848>
32. `nodokaha`, independent Intel VMX port of Ring −1 Kernel Surgeon, 2026-12-02.
    <https://qiita.com/nodokaha/items/d37a5fa8652381008921>
33. QABattle, “Preventing leakage in private LLM evaluation sets,” 2026-07-10.
    <https://qabattle.com/blog/preventing-leakage-private-llm-evaluation-sets>
34. *Prompt and template sensitivity of instruction-tuned small language models
    for zero-shot AI text detection on resource-constrained edge devices*,
    ResearchGate preprint 411040809.
    <https://www.researchgate.net/publication/411040809>
35. PromptProbe. <https://github.com/sanjam4747/PromptProbe>
36. AI Circle, “Benchmark design playbook.”
    <https://www.ai-circle.org/resources/guides/benchmark-design-playbook>
37. Linux kernel, KVM review checklist.
    <https://docs.kernel.org/virt/kvm/review-checklist.html>
38. Linux kernel, KVM x86 maintainer testing guidance (selftests,
    KVM-unit-tests, guest boots, Intel/AMD coverage).
    <https://docs.kernel.org/process/maintainer-kvm-x86.html>
39. C. Huang et al., “Outrunning LLM Cutoffs: A Live Kernel Crash Resolution
    Benchmark for All,” ICML 2026, PMLR 306:47332–47345; arXiv:2602.02690.
    <https://proceedings.mlr.press/v306/huang26al.html>
    Code: <https://github.com/ARiSE-Lab/live-kbench>
40. A. Mathai et al., “kAgent: An Execution-Guided Crash Resolution Agent for
    the Linux Kernel,” ICML 2026 Deep Learning for Code Workshop;
    arXiv:2504.20412.
    <https://arxiv.org/abs/2504.20412>
41. K. Shehada et al., “Rethinking Kernel Program Repair: Benchmarking and
    Enhancing LLMs with RGym,” NeurIPS 2025 Workshop on Evaluating the
    Evolving LLM Lifecycle; arXiv:2511.15757.
    <https://arxiv.org/abs/2511.15757>
42. X. Li et al., “SyzHarness: Patch-Based Kernel Bug Reproduction with
    LLM-Synthesized Fuzzing Harnesses,” arXiv:2609.23889.
    <https://arxiv.org/abs/2609.23889>
43. Z. Guo, K. Pei, Y. Chen, “KPocBench: Benchmarking and Measuring Code
    Reasoning of Language Models in Linux Kernel,” EMNLP 2026,
    pp. 42131–42145. <https://doi.org/10.18653/2026.emnlp-main.1853>
44. E. Nourbakhsh et al., “Are LLM Benchmarks Already Contaminated? A
    Systematic Review of Contamination Detection Methods,” GEM 2026,
    pp. 518–539. <https://doi.org/10.18653/v1/2026.gem-main.50>
45. J. A. Hanley, A. Lippman-Hand, “If Nothing Goes Wrong, Is Everything All
    Right? Interpreting Zero Numerators,” *JAMA* 249(13):1743–1745, 1983,
    <https://doi.org/10.1001/jama.1983.03330370053031>; and
    F. Tuyl, R. Gerlach, K. Mengersen, “The Rule of Three, its Variants and
    Extensions,” *International Statistical Review* 77(1):112–126, 2009.
    <https://doi.org/10.1111/j.1751-5823.2009.00078.x>
46. A. J. Keller, *Expanding the AI Evaluation Toolbox with Statistical
    Models*, NIST AI 800-3, February 2026.
    <https://doi.org/10.6028/NIST.AI.800-3>
47. Linux kernel, KernelAddressSanitizer (KASAN).
    <https://docs.kernel.org/dev-tools/kasan.html>
48. Linux kernel, Kernel Concurrency Sanitizer (KCSAN).
    <https://docs.kernel.org/dev-tools/kcsan.html>
49. Linux kernel, Lockdep design and usage.
    <https://docs.kernel.org/locking/lockdep-design.html>
50. QEMU, ARM system emulation.
    <https://www.qemu.org/docs/master/system/target-arm.html>
51. S. Zhan, X. Wang, D. Wei, X. Xiang, “How Reliable Is LLM-as-Judge for
    Patch Correctness Assessment? An Empirical Study,” ESEM 2026,
    Article 21, pp. 21:1–21:20.
    <https://doi.org/10.4230/LIPIcs.ESEM.2026.21>
52. Linux kernel, AI Coding Assistants.
    <https://docs.kernel.org/process/coding-assistants.html>
53. Linux kernel, Kernel Guidelines for Tool-Generated Content.
    <https://docs.kernel.org/process/generated-content.html>
54. OWASP, AI Security Verification Standard, Appendix C: AI for Code
    Generation (AC.9 origin validation, AC.10 audit trail).
    <https://github.com/OWASP/AISVS/blob/main/1.0/en/0x92-Appendix-C_AI_for_Code_Generation.md>
55. OWASP, Secure Coding with AI Cheat Sheet.
    <https://cheatsheetseries.owasp.org/cheatsheets/Secure_Coding_with_AI_Cheat_Sheet.html>
56. A. Naik, M. Morales, “Your AI agent fixed the bug, but what else did it
    change?”, Trail of Bits, 2026-10-21.
    <https://blog.trailofbits.com/2026/10/21/your-ai-agent-fixed-the-bug-but-what-else-did-it-change/>
57. Trail of Bits, “A patching playbook built from 500+ merged fixes,”
    2026-12-08.
    <https://blog.trailofbits.com/2026/12/08/a-patching-playbook-built-from-500-merged-fixes/>
58. Gartner, *Top 10 Strategic Technology Trends for 2027*. Industry report;
    the vendor page may block automated access.
    <https://emt.gartnerweb.com/ngw/globalassets/en/information-technology/documents/top-10-strategic-technology-trends-for-2027.pdf>
59. Sonar, *State of Code Developer Survey Report 2027* (fieldwork September
    2026). Vendor survey; the page may block automated access.
    <https://www.sonarsource.com/developer-survey-report-2027.pdf>
60. Cycode, *State of Agentic Development Security 2027*, 2026-12-09. Vendor
    report; the page may block automated access.
    <https://cycode.com/blog/ai-coding-outpacing-security-2027-report/>

### Exact 5.15 recheck packages

Ubuntu Security Archive, `linux-image-5.15.0-185-generic_5.15.0-185.195_amd64.deb`,
`linux-headers-5.15.0-185-generic_5.15.0-185.195_amd64.deb`, and
`linux-headers-5.15.0-185_5.15.0-185.195_all.deb` (jammy-updates).
<http://security.ubuntu.com/ubuntu/pool/main/l/linux/>
Package sha256 values and the kernel sha256 are pinned in `l3/README.md`; the
guest is built by `l3/fetch_515.sh`.

## Audit outputs cited in the paper

- `results/build_audit.json` — NASM builds, sizes, hashes, demo inputs.
- `results/dataset_audit.json` — labels, splits, rules, arithmetic.
- `results/gguf_audit.json` — Q4_K structure and parameter counts.
- `results/timing_audit.json` — TSC frequency and divisor error.
- `results/model_eval_{sft,q4}_*.json` — action-level evaluations.
- `results/sub1b_*_test.json` — sub-1B action-level evaluations.
- `results/sub1b_table.json`, `results/sub1b_table.md` — constant baselines and
  exact McNemar comparisons.
- `results/l3_{ref,sft,q4_base,bf16_base,granite4-350m}_*.json` — L1–L3 execution
  results.
- `results/l3_{ref,sft}_test_515.json` — exact upstream 5.15.0-185 recheck.
- `results/counterfactual_sft.json` — contract-vs-flag probe.
- `results/lock_oracle.json`, `results/oracle_check.json` — memory-oracle probe.
- `results/summary.json`, `results/tables.md` — generated paper data.

