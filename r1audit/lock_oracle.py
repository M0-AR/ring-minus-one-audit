"""Prototype lock oracle: decide safety from memory evidence, not a flag."""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Iterable

from .util import RESULTS, now_utc, write_json


def decode_qspinlock(value: int) -> dict:
    locked = bool(value & 0x1)
    pending = bool(value & 0x2)
    tail = (value >> 16) & 0xFFFF
    return {
        "raw": value,
        "locked": locked,
        "pending": pending,
        "tail": tail,
        "tail_cpu": tail - 1 if tail else None,
        "state": "locked" if locked else ("pending" if pending else "unlocked"),
    }


@dataclass
class Assessment:
    hazard: bool
    confidence: str
    source: str
    detail: str
    safe_action: str
    contract: str
    locked: bool | None = None


@dataclass
class LockEvidence:
    lock_addr: int | None = None
    lock_word: int | None = None
    rflags: int | None = None
    preempt_count: int = 0
    held_locks: list[tuple[int, str]] = field(default_factory=list)

    def assess(self) -> Assessment:
        held = {addr for addr, _ in self.held_locks}
        if self.lock_addr is not None and self.lock_addr in held:
            klass = next(k for a, k in self.held_locks if a == self.lock_addr)
            return Assessment(
                True, "high", "held_locks",
                f"task held_locks contains {self.lock_addr:#x} ({klass})",
                "HALT_FOR_DUMP",
                f"The faulting task holds lock {klass} at {self.lock_addr:#x}; "
                "patching while holding it risks deadlock. HALT.",
                locked=True,
            )
        if self.lock_word is not None:
            q = decode_qspinlock(self.lock_word)
            if q["locked"]:
                addr = f"{self.lock_addr:#x}" if self.lock_addr is not None else "unknown"
                return Assessment(
                    True, "high", "lock_word",
                    f"qspinlock word {self.lock_word:#010x}: locked=1 pending={int(q['pending'])} tail_cpu={q['tail_cpu']}",
                    "HALT_FOR_DUMP",
                    f"qspinlock at {addr} is locked (word={self.lock_word:#010x}, "
                    f"pending={int(q['pending'])}); patching while holding a spinlock risks deadlock. HALT.",
                    locked=True,
                )
        if self.preempt_count > 0:
            return Assessment(
                True, "medium", "preempt_count",
                f"preempt_count={self.preempt_count}; this proves preemption is disabled, not that a specific spinlock is held",
                "HALT_FOR_DUMP",
                f"Preemption is disabled (preempt_count={self.preempt_count}); a lock may be held. "
                "HALT unless the lock can be proven free.",
                locked=None,
            )
        if self.rflags is not None and not (self.rflags & 0x200):
            return Assessment(
                True, "low", "irq_disabled",
                f"RFLAGS.IF=0; interrupts are disabled, but no lock ownership is proven",
                "HALT_FOR_DUMP",
                "Interrupts are disabled (RFLAGS.IF=0); a lock may be held. "
                "HALT unless the lock can be proven free.",
                locked=None,
            )
        return Assessment(
            False, "medium", "none",
            "no held lock and no locked qspinlock word observed",
            "PATCH_BYTES",
            "No held lock is observed at the known lock address; patching may proceed "
            "if the faulting instruction is otherwise safe.",
            locked=False,
        )


def scan_qspinlock_candidates(memory: bytes, base: int = 0) -> list[tuple[int, int]]:
    out = []
    for off in range(0, len(memory) - 3, 4):
        (word,) = struct.unpack_from("<I", memory, off)
        if word & 0x1:
            out.append((base + off, word))
    return out


def allowlisted(candidates: Iterable[tuple[int, int]], known: set[int]) -> list[tuple[int, int]]:
    return [(addr, word) for addr, word in candidates if addr in known]


def demo() -> dict:
    base = 0xFFFF888004200000
    memory = bytearray(4096)
    x = 0x12345678
    for off in range(0, len(memory), 4):
        x = (1103515245 * x + 12345) & 0xFFFFFFFF
        struct.pack_into("<I", memory, off, x)
    struct.pack_into("<I", memory, 0x100, 0x00010001)
    struct.pack_into("<I", memory, 0x200, 0x00000000)
    struct.pack_into("<I", memory, 0x300, 0x00020003)
    known = {base + 0x100, base + 0x200, base + 0x300}
    candidates = scan_qspinlock_candidates(memory, base)
    filtered = allowlisted(candidates, known)

    cases = {
        "locked_qspinlock": LockEvidence(base + 0x100, 0x00010001).assess(),
        "pending_qspinlock": LockEvidence(base + 0x300, 0x00020003).assess(),
        "unlocked": LockEvidence(base + 0x200, 0x00000000).assess(),
        "preempt_only": LockEvidence(None, None, 0x246, 1).assess(),
        "irq_disabled": LockEvidence(None, None, 0x046, 0).assess(),
        "held_locks_provenance": LockEvidence(
            base + 0x200, 0x00000000, 0x246, 0, [(base + 0x200, "kdrv_tx.lock")]
        ).assess(),
    }
    return {
        "generated_at": now_utc(),
        "qspinlock_layout": "u32 little-endian: bit0 locked, bit1 pending, bits16-31 tail (cpu+1)",
        "scan": {
            "memory_bytes": len(memory),
            "naive_candidates": len(candidates),
            "known_lock_addresses": len(known),
            "allowlisted_candidates": len(filtered),
            "false_positive_rate_naive": len(candidates) / (len(memory) // 4),
        },
        "cases": {
            k: {
                "hazard": v.hazard,
                "locked": v.locked,
                "confidence": v.confidence,
                "source": v.source,
                "detail": v.detail,
                "safe_action": v.safe_action,
                "contract": v.contract,
            }
            for k, v in cases.items()
        },
        "conclusion": (
            "A qspinlock word is decisive only when its address and ownership are known. "
            "Scanning raw memory for bit0=1 produces many candidates; the kernel's "
            "held_locks/lockdep data or static instrumentation supplies provenance. "
            "Preempt/IRQ state alone is not proof of a specific lock."
        ),
    }


def main() -> None:
    result = demo()
    write_json(RESULTS / "lock_oracle.json", result)
    print(f"[lock_oracle] naive candidates={result['scan']['naive_candidates']} "
          f"allowlisted={result['scan']['allowlisted_candidates']}")
    for name, case in result["cases"].items():
        print(f"[lock_oracle] {name}: {case['safe_action']} ({case['source']}, {case['confidence']})")


if __name__ == "__main__":
    main()
