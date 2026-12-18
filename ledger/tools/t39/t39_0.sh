#!/usr/bin/env bash
# T39 step 0: how far is the native expert-down arithmetic (int8 activations, dp4a) from an F32
# teacher (F32 SiTU + F32-activation GEMV on the same packed weights)? Scratch tree astral-t39,
# ASTRAL_T39=lo,hi (physical layers, ntok = 1 decode). Pre-registered reading: the engine is
# bit-reproducible, so the noise is the shape control N0 (llama.cpp ub1 vs ub512 on the same 2040
# positions, w2/LATEST/n0.json: KL mean, p99). Layer 6 (T39-A) below N0 mean -> NO_BENEFIT.
set -u
source "$HOME/inkling-lab-v3/env.sh"
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; S="$LAB/src/astral-t39"; AST="$S/target/release/astral"; PY="$LAB/venv/bin/python"; R="$LAB/runs"
O="$R/t39/$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O"; W=$(cat "$R/w2/LATEST")
G=$(ls -d "$(cat "$R/w1/LATEST")"/golden/*-golden | tail -1); BASE="$G/kld_base_c512x8.bin"
guard || exit 3
rm -rf "$S/crates"; mkdir -p "$S"
tar -C "$LAB/src/astral" --exclude='./target*' --exclude=./.git -cf - . | tar -C "$S" -xf -
( cd "$S" && patch -p1 < "$LAB/pkg/tools/t39/t39.patch" ) || exit 1
( cd "$S" && export CARGO_TARGET_DIR="$S/target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" && set -o pipefail && nice -n 10 cargo build --release 2>&1 | grep -E "^error|Finished" ) || exit 1
guard || exit 3
k() { "$PY" -I "$R/kld.py" "$1" "$2" | "$PY" -I -c "import json,sys; d=json.load(sys.stdin); print('KL mean %.6f p99 %.5f max %.4f top1@0.5 %.4f ppl %.4f' % (d['kld_mean'], d['kld_p99'], d['kld_max'], d['top1_agree_margin_ge_0.5'], d['ppl_q']))"; }
"$LAB/src/astral/target/release/astral" dump-logits "$A1" "$BASE" "$O/native.bin" > "$O/native.log" 2>&1 || exit 1
"$AST" dump-logits "$A1" "$BASE" "$O/off.bin" > "$O/off.log" 2>&1 || exit 1
cmp -s "$O/native.bin" "$O/off.bin" && echo "off: logits identical" || echo "off: logits DIFFER"
echo "N0: $("$PY" -I -c "import json; d=json.load(open('$W/n0.json')); print('KL mean %.6f p99 %.5f' % (d['kld_mean'], d['kld_p99']))")"
echo "llama ub512 || native: $(k "$BASE" "$O/native.bin")"
for t in 6,6 6,17 0,23; do
  ASTRAL_T39=$t "$AST" dump-logits "$A1" "$BASE" "$O/t_$t.bin" > "$O/t_$t.log" 2>&1 || { echo "$t dump FAILED"; tail -3 "$O/t_$t.log"; continue; }
  echo "$t | native || teacher: $(k "$O/native.bin" "$O/t_$t.bin") | llama || teacher: $(k "$BASE" "$O/t_$t.bin")"
  [ $t = 6,6 ] && { ASTRAL_T39=$t "$AST" dump-logits "$A1" "$BASE" "$O/t2.bin" > /dev/null 2>&1; cmp -s "$O/t_$t.bin" "$O/t2.bin" && echo "6,6 repeat: identical" || echo "6,6 repeat: DIFFER"; }
done
rm -f "$O"/*.bin; guard || exit 3; echo T39_0_DONE
