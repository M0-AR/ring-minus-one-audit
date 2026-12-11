#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UP="$ROOT/artifacts/upstream/04-ring1-kernel-surgeon"
KREL="${KREL:-$(uname -r)}"
KDIR="${KDIR:-/usr/src/linux-headers-$KREL}"

test -d "$KDIR" || {
    echo "missing kernel headers: $KDIR" >&2
    echo "set KDIR to a matching headers tree" >&2
    exit 1
}
test -x /usr/bin/busybox || {
    echo "missing /usr/bin/busybox (upstream initramfs script expects it)" >&2
    exit 1
}

make -C "$ROOT/l3/bench_mod" KDIR="$KDIR"

mkdir -p "$ROOT/artifacts/kernel"
PROJ="$UP" bash "$UP/scripts/build_verifier_initramfs.sh" \
    "$ROOT/l3/bench_mod/surgeon_bench.ko" \
    "$ROOT/artifacts/kernel/verifier-initramfs.cpio.gz"

echo "module: $ROOT/l3/bench_mod/surgeon_bench.ko"
echo "initrd: $ROOT/artifacts/kernel/verifier-initramfs.cpio.gz"
