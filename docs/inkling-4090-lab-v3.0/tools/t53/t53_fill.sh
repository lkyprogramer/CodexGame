#!/usr/bin/env bash
# T53 fills: (a) DSpark at 130944 (KV8), skipped by t53.sh as "same limit" although DSpark runs at
# 200K under KV8; (b) T21 burst with arms interleaved (t53.sh ran cur x3 then old x3, so drift was
# not separated). Same binaries and formats as t53.sh. usage: t53_fill.sh CUR OLD
set -u
source "$HOME/inkling-lab-v3/env.sh"
CUR=$1; OLD=$2
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; DF="$MODELS/dflash2"; DS="$MODELS/inkling-native"
O=$(cat "$LAB/runs/t53/LATEST")/fill; mkdir -p "$O"; guard || exit 3
sha256sum "$CUR" "$OLD" > "$O/identity.txt"
bin() { [ "$1" = cur ] && echo "$CUR" || echo "$OLD"; }
for r in 1 2 3; do
  [ $((r % 2)) = 1 ] && arms="cur old" || arms="old cur"
  for a in $arms; do
    out="$O/dsp_130944_${a}_$r.log"
    env ASTRAL_KV8=1 ASTRAL_SPEC_REPS=1 "$(bin $a)" spec-generate "$A1" "$DS" 6 256 "@$(cat "$LAB/runs/t53/LATEST")/p130944.ids" > "$out" 2>&1; rc=$?
    echo "dsp 130944 $a $r rc=$rc $(grep -E '^prompt|^run 0' "$out" | cut -c1-260) | $(grep -E '^plain decode' "$out")" | tee -a "$O/fill.txt"
  done
done
for r in 1 2 3; do for a in cur old; do
  AST="$(bin $a)" OUTROOT="$O/t21_$a" DRAFT="$DF" ALT="$DS" ALT_FROM=4096 CONFIGS=burst REPS=1 bash "$LAB/pkg/tools/t21/t21_cost.sh" > "$O/t21_${a}_$r.log" 2>&1
  echo "t21 $a $r rc=$? $(tail -3 "$O/t21_${a}_$r.log" | tr '\n' ' ')" | tee -a "$O/t21.txt"
done; done
guard || exit 3
echo FILL_DONE
