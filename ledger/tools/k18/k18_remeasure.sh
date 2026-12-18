#!/usr/bin/env bash
# K18: speculative throughput again with spec-generate timing its decode loop itself (fork after
# b43c180; before, decode = whole run - a separate prefill, and at 200K the prefill's jitter of a
# few tenths of a second leaked into a 64-token decode). Builds $LAB/src/astral, checks the default
# token SHA, then DFlash2 k = 7 / DSpark k = 6, 64 tokens, ASTRAL_ATTN_ROWS = 1 and 4, two processes
# each at 200K: L = 1000 / 32768 (f16), 130944 (ASTRAL_KV8=1), 204800 (FP8); then t44_cap.sh spec
# (256 tokens after 204800, peaks).
# usage: k18_remeasure.sh
set -u
source "$HOME/inkling-lab-v3/env.sh"
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; AST="$LAB/src/astral/target/release/astral"; PY="$LAB/venv/bin/python"
O="$LAB/runs/k18/$(date -u +%Y%m%dT%H%M%SZ)-remeasure"; mkdir -p "$O"; echo "$O" > "$LAB/runs/k18/LATEST_REMEASURE"
ids() { "$PY" -I -c "import json,sys; print(' '.join(map(str, json.load(open(sys.argv[1]))[int(sys.argv[3]):int(sys.argv[3])+int(sys.argv[2])])))" "$LAB/runs/t17/inputs/ids.json" "$1" "$2"; }
rc=0
guard || exit 3
bash "$LAB/pkg/tools/k18/k18_step2.sh" "build res" > "$O/build.out" 2>&1; grep -E "Finished|^error|astral$" "$O/build.out"
W=$(cat "$LAB/runs/w2/LATEST")/t13
"$AST" spec-generate "$A1" "$MODELS/inkling-native" 6 256 "@$W/p00.ids" > "$O/sha_default.txt" 2>&1
s=$(grep -o "spec tokens: \[[^]]*\]" "$O/sha_default.txt" | sha256sum | cut -c1-16); echo "default sha $s (expect 076da14dfe9309d4)"; [ "$s" = 076da14dfe9309d4 ] || rc=1
run() {   # L env-tag draft rows rep
  local L=$1 tag=$2 c=$3 m=$4 r=$5 d="$MODELS/dflash2" k=7 e=(X=1)
  [ $c = dsp ] && { d="$MODELS/inkling-native"; k=6; }
  [ $tag = kv8 ] && e=(ASTRAL_KV8=1)
  env "${e[@]}" ASTRAL_ATTN_ROWS=$m "$AST" spec-generate "$A1" "$d" $k 64 "@$O/p$L.ids" > "$O/spec_${L}_${tag}_${c}_r${m}_$r.log" 2>&1
  echo "$L $tag $c rows $m #$r | $(grep -E "^run" "$O/spec_${L}_${tag}_${c}_r${m}_$r.log" | grep -oE "decode [0-9]+ tok in [0-9.]+ s = [0-9.]+ tok/s; [0-9]+ rounds" | paste -sd "|") | $(grep -o "plain decode [0-9]* tok at [0-9.]* tok/s" "$O/spec_${L}_${tag}_${c}_r${m}_$r.log") | $(grep -o "equals plain greedy for the first [0-9]* / [0-9]*" "$O/spec_${L}_${tag}_${c}_r${m}_$r.log")"
}
{
  ids 1000 200000 > "$O/p1000.ids"; for m in 1 4; do run 1000 f16 df2 $m 1; done
  ids 32768 0 > "$O/p32768.ids"; for m in 1 4; do run 32768 f16 df2 $m 1; done
  ids 130944 0 > "$O/p130944.ids"; for m in 1 4; do run 130944 kv8 df2 $m 1; done
  ids 204800 0 > "$O/p204800.ids"; for r in 1 2; do for c in df2 dsp; do for m in 1 4; do run 204800 fp8 $c $m $r; done; done; done
} | tee "$O/speed.txt"
rm -f "$O"/p*.ids
[ "$(grep -c "equals plain greedy for the first 64 / 64" "$O/speed.txt")" = 14 ] || rc=1
guard || exit 3
echo "== cap spec"; bash "$LAB/pkg/tools/t44/t44_cap.sh" spec > "$O/cap.out" 2>&1 || rc=1; grep -E "^spec|rc=" "$O/cap.out"
guard || exit 3
echo "rc=$rc" | tee "$O/STATUS"
echo REMEASURE_DONE
exit $rc
