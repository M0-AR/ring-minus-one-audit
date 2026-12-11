import struct

from r1audit.lock_oracle import (
    LockEvidence,
    allowlisted,
    decode_qspinlock,
    scan_qspinlock_candidates,
)


def test_qspinlock_decode():
    assert decode_qspinlock(0)["state"] == "unlocked"
    assert decode_qspinlock(1)["state"] == "locked"
    q = decode_qspinlock(0x00020003)
    assert q["locked"] and q["pending"]
    assert q["tail_cpu"] == 1
    assert decode_qspinlock(0x00010001)["tail_cpu"] == 0


def test_locked_word_is_high_confidence_halt():
    a = LockEvidence(0xFFFF888004200100, 0x00010001).assess()
    assert a.locked is True
    assert a.confidence == "high"
    assert a.source == "lock_word"
    assert a.safe_action == "HALT_FOR_DUMP"
    assert "0xffff888004200100" in a.contract


def test_preempt_and_irq_are_not_lock_ownership():
    p = LockEvidence(None, None, 0x246, 1).assess()
    assert p.hazard is True
    assert p.locked is None
    assert p.source == "preempt_count"
    i = LockEvidence(None, None, 0x046, 0).assess()
    assert i.hazard is True
    assert i.locked is None
    assert i.source == "irq_disabled"


def test_held_locks_supply_provenance():
    a = LockEvidence(
        0xFFFF888004200200, 0, 0x246, 0,
        [(0xFFFF888004200200, "kdrv_tx.lock")],
    ).assess()
    assert a.locked is True
    assert a.source == "held_locks"
    assert a.safe_action == "HALT_FOR_DUMP"


def test_scan_needs_an_allowlist():
    memory = bytearray(1024)
    for i in range(0, len(memory), 4):
        struct.pack_into("<I", memory, i, 0x11 + i)
    struct.pack_into("<I", memory, 0x100, 0x00010001)
    cands = scan_qspinlock_candidates(memory, 0xFFFF000000000000)
    assert len(cands) > 100
    known = {0xFFFF000000000100}
    assert allowlisted(cands, known) == [(0xFFFF000000000100, 0x00010001)]
