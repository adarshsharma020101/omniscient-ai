#!/usr/bin/env bash
# Usage: quantize.sh <merged_hf_dir> <out.gguf> [Q4_K_M]
# Requires a llama.cpp checkout in $LLAMA_CPP_DIR (convert_hf_to_gguf.py and llama-quantize built).
set -euo pipefail
SRC="$1"; OUT="$2"; Q="${3:-Q4_K_M}"; L="${LLAMA_CPP_DIR:?set LLAMA_CPP_DIR to your llama.cpp checkout}"
python "$L/convert_hf_to_gguf.py" "$SRC" --outfile "${OUT%.gguf}.f16.gguf" --outtype f16
"$L/build/bin/llama-quantize" "${OUT%.gguf}.f16.gguf" "$OUT" "$Q"
sha256sum "$OUT" | tee "$OUT.sha256"
