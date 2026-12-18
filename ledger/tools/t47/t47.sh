#!/usr/bin/env bash
# T47 screen: tail-expert pruning (scratch tree astral-t47, ASTRAL_T47=r,tau_milli: keep ranks < r
# and weights >= tau * largest, renormalise). Identity with pruning off (8,0 = default binary), then
# per setting: KLD of the token-by-token logits on W1's corpus (2040 positions) against the unpruned
# engine, plain 1K decode and DSpark (p00, 512 tokens) speed. Screen only: the gate needs num-3 etc.
set -u
source "$HOME/inkling-lab-v3/env.sh"
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; S="$LAB/src/astral-t47"; AST="$S/target/release/astral"; PY="$LAB/venv/bin/python"; R="$LAB/runs"
O="$R/t47/$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O"; W=$(cat "$R/w2/LATEST")
G=$(ls -d "$(cat "$R/w1/LATEST")"/golden/*-golden | tail -1); BASE="$G/kld_base_c512x8.bin"
guard || exit 3
rm -rf "$S/crates"; mkdir -p "$S"
tar -C "$LAB/src/astral" --exclude='./target*' --exclude=./.git -cf - . | tar -C "$S" -xf -
( cd "$S" && patch -p1 < "$LAB/pkg/tools/t47/t47.patch" ) || exit 1
( cd "$S" && export CARGO_TARGET_DIR="$S/target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" && set -o pipefail && nice -n 10 cargo build --release 2>&1 | grep -E "^error|Finished" ) || exit 1
guard || exit 3
"$LAB/src/astral/target/release/astral" dump-logits "$A1" "$BASE" "$O/base.bin" > "$O/base.log" 2>&1 || exit 1
I=$("$PY" -I -c "import json,sys; print(' '.join(map(str, json.load(open(sys.argv[1]))[200000:201000])))" "$R/t17/inputs/ids.json")
for t in 8,0 6,300 4,200 4,300 4,400 4,500 2,300 6,1001; do
  ASTRAL_T47=$t "$AST" dump-logits "$A1" "$BASE" "$O/c.bin" > "$O/c_$t.log" 2>&1; r=$?
  if [ $t = 8,0 ]; then cmp -s "$O/base.bin" "$O/c.bin" && echo "off: logits identical" || echo "off: logits DIFFER"; fi
  k=$("$PY" -I "$R/kld.py" "$O/base.bin" "$O/c.bin" | "$PY" -I -c "import json,sys; d=json.load(sys.stdin); print('KL mean %.5f p99 %.4f top1 %.4f top1@0.5 %.4f ppl %.4f' % (d['kld_mean'], d['kld_p99'], d['top1_agree'], d['top1_agree_margin_ge_0.5'], d['ppl_q']))")
  ASTRAL_T47=$t ASTRAL_SPEC_NO_CHECK=1 "$AST" spec-generate "$A1" "$MODELS/inkling-native" 7 512 "@$W/t13/p00.ids" > "$O/spec_$t.log" 2>&1
  echo "$t rc=$r | $k | $(ASTRAL_T47=$t "$AST" generate "$A1" 256 $I 2>&1 | grep -oE "at [0-9.]+ tok/s") | spec $(grep -oE "= [0-9.]+ tok/s; [0-9]+ rounds" "$O/spec_$t.log" | tail -1)"
done
rm -f "$O"/*.bin; guard || exit 3; echo T47_DONE
