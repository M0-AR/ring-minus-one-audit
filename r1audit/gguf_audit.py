#!/usr/bin/env python3
"""Parse the published GGUF, count parameters, and verify the model card claims."""
from __future__ import annotations

import json
import struct
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from r1audit.util import (ARTIFACTS, RESULTS, load_config, now_utc,
                          sha256_file, write_json)

GGUF_MAGIC = 0x46554747
# value types
U8, I8, U16, I16, U32, I32, F32, BOOL, STRING, ARRAY, U64, I64, F64 = range(13)

# ggml type -> (name, block_size, bytes_per_block)
GGML_TYPES = {
    0: ("F32", 1, 4), 1: ("F16", 1, 2), 2: ("Q4_0", 32, 18),
    3: ("Q4_1", 32, 20), 6: ("Q5_0", 32, 22), 7: ("Q5_1", 32, 24),
    8: ("Q8_0", 32, 34), 9: ("Q8_1", 32, 36),
    10: ("Q2_K", 256, 84), 11: ("Q3_K", 256, 110), 12: ("Q4_K", 256, 144),
    13: ("Q5_K", 256, 176), 14: ("Q6_K", 256, 210), 15: ("Q8_K", 256, 292),
    16: ("IQ2_XXS", 256, 66), 17: ("IQ2_XS", 256, 74), 18: ("IQ3_XXS", 256, 98),
    19: ("IQ1_S", 256, 50), 20: ("IQ4_NL", 32, 18), 21: ("IQ3_S", 256, 110),
    22: ("IQ2_S", 256, 82), 23: ("IQ4_XS", 256, 136), 24: ("I8", 1, 1),
    25: ("I16", 1, 2), 26: ("I32", 1, 4), 27: ("I64", 1, 8), 28: ("F64", 1, 8),
    29: ("IQ1_M", 256, 56), 30: ("BF16", 1, 2),
}


class Reader:
    def __init__(self, f, size):
        self.f = f
        self.size = size

    def read(self, n):
        b = self.f.read(n)
        if len(b) != n:
            raise EOFError(f"wanted {n}, got {len(b)}")
        return b

    def u32(self):
        return struct.unpack("<I", self.read(4))[0]

    def u64(self):
        return struct.unpack("<Q", self.read(8))[0]

    def string(self):
        n = self.u64()
        return self.read(n).decode("utf-8", "replace")

    def value(self, t):
        if t == U8:
            return self.read(1)[0]
        if t == I8:
            return struct.unpack("<b", self.read(1))[0]
        if t == U16:
            return struct.unpack("<H", self.read(2))[0]
        if t == I16:
            return struct.unpack("<h", self.read(2))[0]
        if t == U32:
            return self.u32()
        if t == I32:
            return struct.unpack("<i", self.read(4))[0]
        if t == F32:
            return struct.unpack("<f", self.read(4))[0]
        if t == BOOL:
            return bool(self.read(1)[0])
        if t == STRING:
            return self.string()
        if t == U64:
            return self.u64()
        if t == I64:
            return struct.unpack("<q", self.read(8))[0]
        if t == F64:
            return struct.unpack("<d", self.read(8))[0]
        if t == ARRAY:
            et = self.u32()
            n = self.u64()
            if et == STRING:
                # Skip content, but count it. Decode only small arrays.
                vals = []
                for i in range(n):
                    s = self.string()
                    if n <= 64:
                        vals.append(s)
                return {"__array__": et, "n": n, "values": vals if n <= 64 else None}
            if et in (U8, I8, BOOL):
                self.read(n)
                return {"__array__": et, "n": n}
            if et == U16 or et == I16:
                self.read(2 * n)
                return {"__array__": et, "n": n}
            if et in (U32, I32, F32):
                self.read(4 * n)
                return {"__array__": et, "n": n}
            if et in (U64, I64, F64):
                self.read(8 * n)
                return {"__array__": et, "n": n}
            raise ValueError(f"array element type {et}")
        raise ValueError(f"value type {t}")


def main() -> None:
    cfg = load_config()
    gguf = ARTIFACTS / "model" / cfg["model"]["file"]
    if not gguf.exists():
        raise SystemExit(f"missing {gguf}; run scripts/fetch_artifacts.sh")
    size = gguf.stat().st_size
    with open(gguf, "rb") as f:
        r = Reader(f, size)
        magic = r.u32()
        version = r.u32()
        tensor_count = r.u64()
        kv_count = r.u64()
        assert magic == GGUF_MAGIC, hex(magic)
        meta = {}
        for _ in range(kv_count):
            key = r.string()
            t = r.u32()
            val = r.value(t)
            meta[key] = val
        tensors = []
        for _ in range(tensor_count):
            name = r.string()
            nd = r.u32()
            dims = [r.u64() for _ in range(nd)]
            ttype = r.u32()
            off = r.u64()
            tensors.append({"name": name, "dims": dims, "type": ttype, "offset": off})
        header_end = f.tell()
        alignment = meta.get("general.alignment", 32)
        data_start = (header_end + alignment - 1) // alignment * alignment

    type_stats = defaultdict(lambda: {"tensors": 0, "params": 0, "bytes": 0})
    total_params = 0
    max_end = 0
    unknown = []
    for t in tensors:
        n = 1
        for d in t["dims"]:
            n *= d
        total_params += n
        if t["type"] not in GGML_TYPES:
            unknown.append((t["name"], t["type"]))
            continue
        name, block, nbytes = GGML_TYPES[t["type"]]
        assert n % block == 0, (t["name"], n, block)
        nb = n // block * nbytes
        type_stats[name]["tensors"] += 1
        type_stats[name]["params"] += n
        type_stats[name]["bytes"] += nb
        max_end = max(max_end, t["offset"] + nb)
    if unknown:
        raise SystemExit(f"unknown ggml types: {unknown[:5]}")

    # Compare with the published HF config.
    hf_cfg_path = ARTIFACTS / "tokenizer" / "config.json"
    hf = json.loads(hf_cfg_path.read_text()) if hf_cfg_path.exists() else {}
    hidden = int(hf.get("hidden_size", 0))
    layers = int(hf.get("num_hidden_layers", 0))
    vocab = int(hf.get("vocab_size", 0))
    inter = int(hf.get("intermediate_size", 0))
    qdim = int(hf.get("num_attention_heads", 0)) * int(hf.get("head_dim", 0))
    kvdim = int(hf.get("num_key_value_heads", 0)) * int(hf.get("head_dim", 0))
    formula_params = vocab * hidden + layers * (
        hidden * qdim + 2 * hidden * kvdim + qdim * hidden + 3 * hidden * inter
        + 2 * hidden) + (0 if hf.get("tie_word_embeddings") else vocab * hidden)

    key_meta = {k: v for k, v in meta.items() if not k.startswith("tokenizer.ggml.")}
    result = {
        "generated_at": now_utc(),
        "file": str(gguf.relative_to(ARTIFACTS.parent)),
        "sha256": sha256_file(gguf),
        "size_bytes": size,
        "magic_ok": magic == GGUF_MAGIC,
        "version": version,
        "tensor_count": tensor_count,
        "metadata_kv_count": kv_count,
        "metadata_selected": {k: key_meta[k] for k in sorted(key_meta)
                              if k in {
                                  "general.architecture", "general.name", "general.file_type",
                                  "general.parameter_count", "general.alignment",
                                  "llama.block_count", "llama.embedding_length",
                                  "llama.feed_forward_length", "llama.context_length",
                                  "llama.attention.head_count", "llama.attention.head_count_kv",
                                  "llama.attention.key_length", "llama.attention.value_length",
                                  "llama.rope.dimension_count", "llama.vocab_size",
                                  "tokenizer.ggml.model", "tokenizer.ggml.bos_token_id",
                                  "tokenizer.ggml.eos_token_id",
                              }},
        "tensor_type_stats": dict(type_stats),
        "n_params_from_tensors": total_params,
        "n_params_from_hf_config_formula": formula_params,
        "hf_config": {k: hf.get(k) for k in [
            "hidden_size", "num_hidden_layers", "num_attention_heads",
            "num_key_value_heads", "head_dim", "intermediate_size", "vocab_size",
            "tie_word_embeddings"]},
        "bits_per_param_file": round(size * 8 / total_params, 4),
        "bits_per_param_tensor_data": round(sum(v["bytes"] for v in type_stats.values()) * 8
                                            / total_params, 4),
        "data_start": data_start,
        "data_bytes_observed_max_offset": max_end,
        "data_bytes_expected": size - data_start,
        "offsets_consistent": max_end <= size - data_start,
        "tensor_names_sample": [t["name"] for t in tensors[:5]] + ["..."] + [t["name"] for t in tensors[-5:]],
        "metadata": {k: (v if not isinstance(v, dict) else {"array_n": v.get("n")})
                     for k, v in meta.items() if k.startswith("tokenizer.ggml.")
                     and not isinstance(v, list)},
    }
    write_json(RESULTS / "gguf_audit.json", result)
    print(f"[gguf] tensors={tensor_count} params={total_params} ({total_params/1e9:.4f}B)")
    print(f"[gguf] file={size} B bpw={result['bits_per_param_file']} "
          f"tensor_data_bpw={result['bits_per_param_tensor_data']}")
    print(f"[gguf] types={ {k: v['tensors'] for k, v in type_stats.items()} }")
    print(f"[gguf] formula_params={formula_params} offsets_ok={result['offsets_consistent']}")


if __name__ == "__main__":
    main()
