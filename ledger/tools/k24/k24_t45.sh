#!/usr/bin/env bash
# K24 T45 checks (v3.0.74; gates written before any run). Prototype $LAB/scratch/k24 with ASTRAL_PREFILL_REUSE=1.
# Gates:
#  diff  t45-diff (row 0 of a verify pass vs a decode step, k 7) after a reused prefill: f16 p = 30000 (14 full blocks + tail) and
#        ASTRAL_KV8=1 p = 130936; rc 0 and "K24 prefill graph reused" in each log.
#  sha   tools/t45/t45_sha.sh with ASTRAL_T45_CANDIDATE = the prototype and ASTRAL_NUMERIC_RUN_ROOT under this run: rc 0.
#        Its prompts (W2 T13 p00 / p05 / p10) are 31-38 tokens, below one 2048-row block, so it cannot reach the reuse path;
#        it is a regression check of the binary only, not evidence for K24 (no marker expected).
#  verdict  PASS only if both hold. guard before and after (exit 3 = stop and notify).
# usage: k24_t45.sh <package tools dir on the 4090 holding t45/t45_sha.sh>
set -u
source "$HOME/inkling-lab-v3/env.sh"
T=${1:?tools dir}
AST="$LAB/scratch/k24/target/release/astral"; A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; PY="$LAB/venv/bin/python"
O="$LAB/runs/k24/t45_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O"; echo "$O" > "$LAB/runs/k24/LATEST_T45"
ids() { "$PY" -I -c "import json,sys; print(' '.join(map(str, json.load(open(sys.argv[1]))[int(sys.argv[3]):int(sys.argv[3])+int(sys.argv[2])])))" "$LAB/runs/t17/inputs/ids.json" "$1" "$2"; }
guard > "$O/guard_before.txt" 2>&1 || exit 3
{ sha256sum "$AST" "$A1" "$T/t45/t45_sha.sh" "$0"; git -C "$LAB/scratch/k24" log --oneline -1; date -u +%FT%TZ; } > "$O/identity.txt"
rc=0
ids 30008 0 > "$O/p30008.ids"; ids 130944 0 > "$O/p130944.ids"
for c in "f16 30000 p30008.ids" "kv8 130936 p130944.ids"; do set -- $c
  e=(X=1); [ $1 = kv8 ] && e=(ASTRAL_KV8=1)
  env "${e[@]}" ASTRAL_PREFILL_REUSE=1 timeout 900 "$AST" t45-diff "$A1" $2 7 "@$O/$3" > "$O/t45_$1_$2.txt" 2>&1; r=$?
  m=$(grep -c 'K24 prefill graph reused' "$O/t45_$1_$2.txt")
  echo "diff $1 p=$2 rc=$r marker=$m $(tail -1 "$O/t45_$1_$2.txt" | cut -c1-120)"
  { [ $r = 0 ] && [ "$m" -ge 1 ]; } || rc=1
done 2>&1 | tee "$O/diff.txt"
grep -qE "rc=[1-9]|marker=0" "$O/diff.txt" && rc=1
ASTRAL_PREFILL_REUSE=1 ASTRAL_T45_CANDIDATE="$AST" ASTRAL_NUMERIC_RUN_ROOT="$O/num" bash "$T/t45/t45_sha.sh" > "$O/sha.txt" 2>&1; r=$?
echo "sha rc=$r marker=$(grep -rc 'K24 prefill graph reused' "$O/num" 2>/dev/null | awk -F: '{s+=$2} END {print s+0}') $(tail -2 "$O/sha.txt" | tr '\n' ' ' | cut -c1-200)" | tee -a "$O/diff.txt"
[ $r = 0 ] || rc=1
guard > "$O/guard_after.txt" 2>&1 || { echo "guard_after rc=3"; exit 3; }
echo "K24_T45 $([ $rc = 0 ] && echo PASS || echo FAIL)" | tee -a "$O/diff.txt"; exit $rc
