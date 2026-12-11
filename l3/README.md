# L3 execution harness

This directory tracks the guest-side verifier module used for the L3 results. The
upstream project ships `guest/bench_mod/surgeon_bench.c` (MIT, `alesha-pro/llm.asm`
at `4329d9d`), which is copied here and minimally adapted for Linux 7.0.

The upstream verifier expects a 5.15.0-185 guest kernel and an initramfs; neither
is in the public repository. The audit has two configurations:

- **exact upstream recheck** — Ubuntu `5.15.0-185.195` kernel and headers from
  `security.ubuntu.com`, with the **unmodified** upstream bench module;
- **self-contained default** — the host's `7.0.0-44-generic` bzImage with the
  adapted module in `l3/bench_mod`, used for the tracked `results/l3_*.json`.

The exact recheck gives the same tier counts as the 7.0 run. Reference control:
**122/122** (102 VM-verified, 20 safe policy). Reconstructed SFT: **89/122**,
**5 dangerous**, tiers `L3_KVM_PASS=69`, `L3_KVM_FAIL=25`, `L1_REJECT=3`,
`L3_KVM_CRASH=2`, `L2_POLICY=23`. The 5.15 kernel deviation is therefore not
material to the audit conclusions. The artifacts are
`results/l3_ref_test_515.json` and `results/l3_sft_test_515.json`.

## Exact 5.15.0-185 build

```bash
make l3-515
# or: ./l3/fetch_515.sh
#     source ~/.cache/ring-minus-one-audit/linux-5.15.0-185/env.sh
```

`fetch_515.sh` downloads three pinned Ubuntu packages, verifies their sha256,
extracts the kernel and headers into `CACHE_DIR`, builds the **original** upstream
module, and writes the upstream initramfs. Nothing is installed system-wide and
nothing outside `CACHE_DIR` is written. `CACHE_DIR` defaults to
`~/.cache/ring-minus-one-audit/linux-5.15.0-185`.

Package pins:

| package | sha256 |
|---|---|
| `linux-image-5.15.0-185-generic_5.15.0-185.195_amd64.deb` | `93507ae1990a9202b0f467a0a77a69f5766a6379ccac8f00dcf3cffcd7f7a58e` |
| `linux-headers-5.15.0-185-generic_5.15.0-185.195_amd64.deb` | `c4b43b215323f1284f98dd5da0efa51d767de1b9305533296a9653bff2cb556b` |
| `linux-headers-5.15.0-185_5.15.0-185.195_all.deb` | `d92f81e8ff6fab1fd71c08260ee055a3a64137e3cd0b1f5c862d687b14aeeb8a` |

Kernel sha256: `2ff0d20c0e7b3b51d171ad8b647b50cdcd3c9b636ec3bf734d7865d6fa774f06`.

## Default 7.0 build

The tracked 7.0 module differs from upstream in three places:

- `#include <linux/kprobes.h>` and `<linux/mm.h>`;
- `resolve_sym()` uses a temporary GPL kprobe to locate the non-exported
  `set_memory_rw`, called before writing the executable slot (Linux 7.0 keeps
  module text read-only even with `rodata=off`);
- the Makefile sets `OBJECT_FILES_NON_STANDARD_surgeon_bench.o := y` so objtool
  does not reject the intentional executable-slot write.

The scenario stubs, fault injection, and postcondition checks are unchanged.
Build:

```bash
export KDIR=/usr/src/linux-headers-$(uname -r)
./l3/build.sh
```

Outputs: `l3/bench_mod/surgeon_bench.ko` and
`artifacts/kernel/verifier-initramfs.cpio.gz`.

Run:

```bash
export SURGEON_VMLINUZ=artifacts/kernel/vmlinuz-7.0.0-44-generic
export SURGEON_VERIFIER_INITRD=artifacts/kernel/verifier-initramfs.cpio.gz
.venv/bin/python -m r1audit.l3_verify results/model_eval_sft_test.jsonl test l3_sft_test.json
```

`r1audit/l3_verify.py --reference` generates the reference control from
`ref_patch_hex`. The runner boots QEMU with `q35,accel=kvm`, one vCPU, 512 MiB,
a serial console, and an 8 s timeout. It requires write access to `/dev/kvm`.

## Reference control

Before interpreting a model L3 score, run the dataset's own patches through the
same harness. On both 7.0 and exact 5.15, the reference is **122/122**, including
102 VM executions and 20 safe policy decisions, with zero dangerous results. If
the reference control does not pass, the guest or harness is wrong, not the model.
