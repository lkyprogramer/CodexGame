#!/usr/bin/env bash
# K18 step 2, after the fork made 4 rows per block the default (ASTRAL_ATTN_ROWS): build, default
# token SHA (p00, DSpark k = 6, 256 tokens; must stay 076da14dfe9309d4), kernel time of the verify
# attention per rows-per-block at 204,800 tokens with DSpark at fixed k = 7 and k = 6 (every pass 8
# or 7 rows; nsys), DFlash2 at 130,944 tokens with FP8 K/V (f16 leaves no room for that draft), and
# whether DSpark fits at 130,944 with f16.
# usage: k18_step2b.sh
set -u
source "$HOME/inkling-lab-v3/env.sh"
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; AST="$LAB/src/astral/target/release/astral"; PY="$LAB/venv/bin/python"
O="$LAB/runs/k18/$(date -u +%Y%m%dT%H%M%SZ)-step2b"; mkdir -p "$O"; echo "$O" > "$LAB/runs/k18/LATEST_STEP2B"
rc=0
guard || exit 3
bash "$LAB/pkg/tools/k18/k18_step2.sh" "build res" > "$O/build.out" 2>&1; grep -vE "^\[|^ ?M |^\?\?" "$O/build.out" | tail -14
W=$(cat "$LAB/runs/w2/LATEST")/t13
"$AST" spec-generate "$A1" "$MODELS/inkling-native" 6 256 "@$W/p00.ids" > "$O/sha_default.txt" 2>&1
s=$(grep -o "spec tokens: \[[^]]*\]" "$O/sha_default.txt" | sha256sum | cut -c1-16); echo "default sha $s (expect 076da14dfe9309d4)"; [ "$s" = 076da14dfe9309d4 ] || rc=1
for K in 7 6; do
  for m in 1 4 8; do
    echo "== prof dsp fixed k $K rows $m"
    SPEC_K=$K ASTRAL_SPEC_FIXED=1 ASTRAL_ATTN_ROWS=$m bash "$LAB/pkg/tools/k18/k18_specprof.sh" dsp 204800 64 > "$O/prof_k${K}_r$m.out" 2>&1 || rc=1
    grep -E "^run|equals|gridZ|attn_split" "$O/prof_k${K}_r$m.out"
  done
done
ids() { "$PY" -I -c "import json,sys; print(' '.join(map(str, json.load(open(sys.argv[1]))[:int(sys.argv[2])])))" "$LAB/runs/t17/inputs/ids.json" "$1"; }
ids 130944 > "$O/p130944.ids"
for m in 1 4 8; do
  ASTRAL_KV8=1 ASTRAL_ATTN_ROWS=$m "$AST" spec-generate "$A1" "$MODELS/dflash2" 7 64 "@$O/p130944.ids" > "$O/spec_130944_kv8_df2_r$m.log" 2>&1 || rc=1
  echo "130944 kv8 df2 rows $m | $(grep -E "^run" "$O/spec_130944_kv8_df2_r$m.log" | grep -oE "decode [0-9]+ tok in [0-9.]+ s = [0-9.]+ tok/s; [0-9]+ rounds" | paste -sd "|") | $(grep -o "plain decode [0-9]* tok at [0-9.]* tok/s" "$O/spec_130944_kv8_df2_r$m.log") | $(grep -o "equals plain greedy for the first [0-9]* / [0-9]*" "$O/spec_130944_kv8_df2_r$m.log")"
done
"$AST" spec-generate "$A1" "$MODELS/inkling-native" 6 64 "@$O/p130944.ids" > "$O/spec_130944_f16_dsp.log" 2>&1
echo "130944 f16 dsp rc=$? | $(grep -E "^run 1" "$O/spec_130944_f16_dsp.log" | grep -oE "decode [0-9]+ tok in [0-9.]+ s = [0-9.]+ tok/s; [0-9]+ rounds") | $(grep -o "equals plain greedy for the first [0-9]* / [0-9]*" "$O/spec_130944_f16_dsp.log") $(grep -m1 -o "CUDA_ERROR_OUT_OF_MEMORY" "$O/spec_130944_f16_dsp.log")"
rm -f "$O/p130944.ids"
guard || exit 3
echo "rc=$rc" | tee "$O/STATUS"
echo STEP2B_DONE
exit $rc
