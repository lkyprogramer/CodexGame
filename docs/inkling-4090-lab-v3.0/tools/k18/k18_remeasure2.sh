#!/usr/bin/env bash
# Rest of the remeasurement after the spec-generate timing fix: t44_cap.sh spec (256 tokens after
# 204800), then T43 phase 3's long prompts (T17 corpus, f16 K/V, k = 7, 128 tokens, two runs):
# 32K / 64K with DFlash2 and DSpark, 120K (ctx 122880) with DFlash2 only. No build.
set -u
source "$HOME/inkling-lab-v3/env.sh"
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; AST="$LAB/src/astral/target/release/astral"; PY="$LAB/venv/bin/python"
O="$LAB/runs/k18/$(date -u +%Y%m%dT%H%M%SZ)-remeasure2"; mkdir -p "$O"; echo "$O" > "$LAB/runs/k18/LATEST_REMEASURE2"
rc=0; guard || exit 3
sha256sum "$AST"
bash "$LAB/pkg/tools/t44/t44_cap.sh" spec > "$O/cap.out" 2>&1 || rc=1; grep -E "^spec|rc=" "$O/cap.out"
for K in 32 64 120; do
  L=$((K * 1024)); [ $K = 120 ] && L=$((122880 - 256))
  "$PY" -I -c "import json,sys; print(' '.join(map(str, json.load(open(sys.argv[1]))[:int(sys.argv[2])])))" "$LAB/runs/t17/inputs/ids.json" $L > "$O/p.ids"
  for c in df2 dsp; do
    [ $K = 120 ] && [ $c = dsp ] && continue
    d="$MODELS/dflash2"; [ $c = dsp ] && d="$MODELS/inkling-native"
    ASTRAL_CTX=$((L + 256)) "$AST" spec-generate "$A1" "$d" 7 128 "@$O/p.ids" > "$O/${K}k_$c.log" 2>&1 || rc=1
    echo "${K}k $c | $(grep -E "^run" "$O/${K}k_$c.log" | grep -oE "decode .*tokens/round" | paste -sd "|") | $(grep -oE "plain decode .*" "$O/${K}k_$c.log")"
  done
done
rm -f "$O/p.ids"
guard || exit 3
echo "rc=$rc"; echo REMEASURE2_DONE; exit $rc
