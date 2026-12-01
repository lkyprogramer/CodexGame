#!/usr/bin/env bash
# T45 natural greedy equivalence for DSpark fixed k=1/3/6, adaptive and DFlash2 k=7.
set -uo pipefail
source "$HOME/inkling-lab-v3/env.sh"
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; AST="$LAB/src/astral/target/release/astral"
O="$LAB/runs/t45/$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$LAB/runs/t45"; mkdir "$O" || exit 1
echo "$O" > "$LAB/runs/t45/LATEST"
guard || exit 3
{ git -C "$LAB/src/astral" rev-parse HEAD; git -C "$LAB/src/astral" status --short; sha256sum "$AST"; } > "$O/identity.txt"
W=$(cat "$LAB/runs/w2/LATEST")/t13
cp "$W/p00.ids" "$W/p05.ids" "$W/p10.ids" "$O/" || exit 1
unset ASTRAL_SPEC_FORCE ASTRAL_SPEC_NO_CHECK ASTRAL_SPEC_FIXED ASTRAL_SAMPLE ASTRAL_SPEC_SCORE_ROWS
rc=0
for p in p00 p05 p10; do
  for c in k1 k3 k6 burst df2; do
    case $c in
      k*) e=(ASTRAL_SPEC_FIXED=1); d="$MODELS/inkling-native"; k=${c#k};;
      burst) e=(X=1); d="$MODELS/inkling-native"; k=6;;
      df2) e=(X=1); d="$MODELS/dflash2"; k=7;;
    esac
    env "${e[@]}" ASTRAL_SPEC_REPS=1 ASTRAL_SPEC_LOG="$O/$p.$c.rounds.jsonl" \
      "$AST" spec-generate "$A1" "$d" "$k" 256 "@$O/$p.ids" > "$O/$p.$c.txt" 2>&1 || { echo "$p $c rc=$?"; rc=1; }
  done
done
"$LAB/venv/bin/python" -I "$LAB/pkg/tools/t45/t45_tokens.py" "$O" || rc=1
guard || exit 3
echo "rc=$rc" | tee "$O/STATUS"
exit "$rc"
