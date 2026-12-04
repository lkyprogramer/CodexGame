#!/usr/bin/env bash
# Cross-check qwen4-ref (NVFP4, f64 CPU) against llama.cpp's Qwen4 (UD-Q4_K_M GGUF) on the same token ids:
# xm-llama-score E1 jobs with first = 1, run on the CPU only (no GPU context: CUDA_VISIBLE_DEVICES is empty).
# A diagnostic, not an XM run: the identity variables only satisfy the scorer.
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
R=${1:?qwen4-ref run dir}
while ! grep -q DONE "$R/STATUS"; do sleep 20; done
bash scratch/safe_io.sh || { echo "timing phase: not running"; exit 2; }
XB="$LAB/build/xm-llama-1579b02/xm-llama-score"
D="$MODELS/qwen4/unsloth-qwen4-35b-a3b-gguf@85a5118/UD-Q4_K_M"; M="$D/Qwen4-35B-A3B-UD-Q4_K_M-00001-of-00002.gguf"
TOK="$MODELS/qwen4/qwen-qwen4-35b-a3b@849378c/tokenizer-compat/tokenizer.json"
: > "$R/llama_jobs.jsonl"
for f in "$R"/p*.ids; do
  b=$(basename "$f" .ids)
  "$LAB/venv-q4/bin/python" -I -c 'import json, sys; ids = [int(x) for x in open(sys.argv[1]).read().split()]; n = len(open(sys.argv[2], "rb").read()); print(json.dumps({"item": sys.argv[3], "kind": "e1s", "ids": ids, "first": 1, "scored_bytes": n, "prompt_bytes": n, "row": {}}))' "$f" "$R/$b.txt" "$b" >> "$R/llama_jobs.jsonl" || exit 1
done
env -u CUDA_VISIBLE_DEVICES CUDA_VISIBLE_DEVICES= \
  XM_ENGINE_COMMIT=1579b02545274244eb159d204218d8dfab37baf0 XM_BINARY_SHA256=$(sha256sum "$XB" | cut -c1-64) \
  XM_MODEL_ID=qwen4-35b-a3b-ud-q4km XM_ASSET_SHA256=$(printf '%s' "$M" | sha256sum | cut -c1-64) XM_PROFILE=diag/llamacpp-cpu \
  XM_TOKENIZER_SHA256=$(sha256sum "$TOK" | cut -c1-64) XM_LLAMA_ARGS="-ngl 0 -t 8 -b 512 -ub 512" \
  nice -n 19 "$XB" xm-score "$M" "$R/llama_jobs.jsonl" "$R/llama_out.jsonl" > "$R/llama.log" 2>&1
echo "$(date -u +%FT%TZ) llama rc=$?" | tee -a "$R/STATUS"
