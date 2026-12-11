#!/usr/bin/env bash
# Fetch and assemble the exact upstream 5.15.0-185 L3 guest.
# All downloads are pinned by sha256; nothing is written outside CACHE_DIR.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UP="$ROOT/artifacts/upstream/04-ring1-kernel-surgeon"
CACHE="${CACHE_DIR:-$HOME/.cache/ring-minus-one-audit/linux-5.15.0-185}"
BASE="http://security.ubuntu.com/ubuntu/pool/main/l"

mkdir -p "$CACHE"

fetch() {
    local name="$1" url="$2" sha="$3"
    if [[ ! -s "$CACHE/$name" ]]; then
        echo "[515] downloading $name"
        curl -fL --retry 3 --retry-delay 2 --connect-timeout 20 --max-time 600 \
            -o "$CACHE/$name.part" "$url"
        mv "$CACHE/$name.part" "$CACHE/$name"
    fi
    echo "$sha  $CACHE/$name" | sha256sum -c -
}

fetch linux-image-5.15.0-185-generic_5.15.0-185.195_amd64.deb \
    "$BASE/linux-signed/linux-image-5.15.0-185-generic_5.15.0-185.195_amd64.deb" \
    93507ae1990a9202b0f467a0a77a69f5766a6379ccac8f00dcf3cffcd7f7a58e
fetch linux-headers-5.15.0-185-generic_5.15.0-185.195_amd64.deb \
    "$BASE/linux/linux-headers-5.15.0-185-generic_5.15.0-185.195_amd64.deb" \
    c4b43b215323f1284f98dd5da0efa51d767de1b9305533296a9653bff2cb556b
fetch linux-headers-5.15.0-185_5.15.0-185.195_all.deb \
    "$BASE/linux/linux-headers-5.15.0-185_5.15.0-185.195_all.deb" \
    d92f81e8ff6fab1fd71c08260ee055a3a64137e3cd0b1f5c862d687b14aeeb8a

if [[ ! -x "$CACHE/root/boot/vmlinuz-5.15.0-185-generic" ]]; then
    rm -rf "$CACHE/root"
    mkdir -p "$CACHE/root"
    for deb in "$CACHE"/*.deb; do
        dpkg-deb -x "$deb" "$CACHE/root"
    done
fi

KDIR="$CACHE/root/usr/src/linux-headers-5.15.0-185-generic"
test -f "$KDIR/Module.symvers" || {
    echo "[515] missing headers in $KDIR" >&2
    exit 1
}

rm -rf "$CACHE/bench_mod"
cp -a "$UP/guest/bench_mod" "$CACHE/bench_mod"
make -C "$CACHE/bench_mod" KDIR="$KDIR" >/dev/null

mkdir -p "$CACHE/proj/build"
PROJ="$CACHE/proj" bash "$UP/scripts/build_verifier_initramfs.sh" \
    "$CACHE/bench_mod/surgeon_bench.ko" \
    "$CACHE/verifier-initramfs.cpio.gz" >/dev/null

cat > "$CACHE/env.sh" <<EOF
export SURGEON_VMLINUZ="$CACHE/root/boot/vmlinuz-5.15.0-185-generic"
export SURGEON_VERIFIER_INITRD="$CACHE/verifier-initramfs.cpio.gz"
export SURGEON_HARNESS_NOTE="exact upstream 5.15 kernel + original upstream module"
EOF

echo "[515] ready: source $CACHE/env.sh"
echo "[515] kernel: $CACHE/root/boot/vmlinuz-5.15.0-185-generic"
echo "[515] initrd: $CACHE/verifier-initramfs.cpio.gz"
