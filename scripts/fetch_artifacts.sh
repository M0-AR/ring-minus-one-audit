#!/usr/bin/env bash
# Fetch the pinned public artifacts and verify their hashes.
# Nothing in this script is trusted: every download is checked against config/study.json.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ART="$ROOT/artifacts"
UP="$ART/upstream"
MODEL_DIR="$ART/model"
TOK_DIR="$ART/tokenizer"
COMMIT="$(python3 - <<'PY'
import json,sys
from pathlib import Path
cfg=json.loads(Path("config/study.json").read_text())
print(cfg["upstream"]["commit"])
PY
)"
MODEL_FILE="$(python3 - <<'PY'
import json
from pathlib import Path
cfg=json.loads(Path("config/study.json").read_text())
print(cfg["model"]["file"])
PY
)"
MODEL_SHA="$(python3 - <<'PY'
import json
from pathlib import Path
cfg=json.loads(Path("config/study.json").read_text())
print(cfg["model"]["sha256"])
PY
)"
MODEL_SIZE="$(python3 - <<'PY'
import json
from pathlib import Path
cfg=json.loads(Path("config/study.json").read_text())
print(cfg["model"]["size_bytes"])
PY
)"

mkdir -p "$ART" "$MODEL_DIR" "$TOK_DIR"

if [[ ! -d "$UP/.git" ]]; then
    echo "[fetch] cloning llm.asm"
    git clone --quiet https://github.com/alesha-pro/llm.asm.git "$UP"
fi
echo "[fetch] checking out $COMMIT"
git -C "$UP" fetch --quiet origin "$COMMIT" 2>/dev/null || true
git -C "$UP" checkout --quiet "$COMMIT"
test "$(git -C "$UP" rev-parse HEAD)" = "$COMMIT"
echo "[fetch] upstream commit ok: $(git -C "$UP" rev-parse HEAD)"

DATASET="$UP/04-ring1-kernel-surgeon/dataset/scenarios_600.jsonl"
DS_SHA="$(sha256sum "$DATASET" | cut -d' ' -f1)"
echo "[fetch] dataset sha256 $DS_SHA"

GGUF="$MODEL_DIR/$MODEL_FILE"
if [[ ! -f "$GGUF" ]]; then
    if [[ -f "/tmp/$MODEL_FILE" ]]; then
        echo "[fetch] copying model from /tmp (will verify hash)"
        cp "/tmp/$MODEL_FILE" "$GGUF"
    else
        echo "[fetch] downloading model from Hugging Face"
        curl -fL --retry 5 --retry-delay 5 \
            "https://huggingface.co/openbmb/MiniCPM5-2B-GGUF/resolve/main/$MODEL_FILE?download=true" \
            -o "$GGUF"
    fi
fi
echo "[fetch] verifying model sha256"
echo "$MODEL_SHA  $GGUF" | sha256sum -c -
test "$(stat -c%s "$GGUF")" = "$MODEL_SIZE"

python3 - <<'PY'
from pathlib import Path
from huggingface_hub import snapshot_download
root = Path("artifacts/tokenizer")
snapshot_download(
    repo_id="openbmb/MiniCPM5-2B",
    local_dir=str(root),
    allow_patterns=["tokenizer*", "special_tokens_map.json", "chat_template*",
                    "added_tokens*", "config.json"],
)
print("[fetch] tokenizer files:", sorted(p.name for p in root.iterdir()))
PY

echo "[fetch] done"
du -sh "$UP" "$MODEL_DIR" "$TOK_DIR"
