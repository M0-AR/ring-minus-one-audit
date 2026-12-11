"""Shared helpers: paths, hashing, JSON, statistics, provenance."""
from __future__ import annotations

import json
import math
import os
import hashlib
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config"
RESULTS = ROOT / "results"
ARTIFACTS = ROOT / "artifacts"
FIG = ROOT / "fig"
DOCS = ROOT / "docs"


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_config() -> dict:
    return json.loads((CONFIG / "study.json").read_text())


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=False) + "\n")


def read_json(path: Path) -> dict:
    return json.loads(path.read_text())


def run(cmd: list[str], cwd: Path | None = None, env: dict | None = None,
        timeout: int = 600, check: bool = False) -> dict:
    t0 = datetime.now(timezone.utc)
    proc = subprocess.run(
        cmd, cwd=str(cwd) if cwd else None,
        env={**os.environ, **env} if env else None,
        capture_output=True, text=True, timeout=timeout,
    )
    return {
        "cmd": cmd,
        "cwd": str(cwd) if cwd else None,
        "returncode": proc.returncode,
        "stdout": proc.stdout[-8000:],
        "stderr": proc.stderr[-8000:],
        "duration_s": round((datetime.now(timezone.utc) - t0).total_seconds(), 3),
        "checked": check,
    }


def wilson(k: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    denom = 1.0 + z * z / n
    centre = p + z * z / (2.0 * n)
    half = z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n))
    return ((centre - half) / denom, (centre + half) / denom)


def rule_of_three_upper(n: int) -> float:
    """95% one-sided upper bound for 0 observed events in n Bernoulli trials."""
    return 3.0 / n if n else float("nan")


def require_path(path: Path, hint: str = "") -> Path:
    if not path.exists():
        raise SystemExit(f"missing required path: {path}. {hint}")
    return path


def main_guard(fn):
    try:
        fn()
    except BrokenPipeError:
        sys.exit(0)
