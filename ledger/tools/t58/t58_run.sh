#!/usr/bin/env bash
# T58 (v3.0.149): LoopCD-Hidden L0 / L1 and token-level early-exit margins on A4 and A1. Measurement
# only; the decode path is unchanged. One ls-diag session per model over the 40 T21 prompts (see
# t58_prompts.py), with ASTRAL_LS_OMEGA=0.1,0.2,0.3,0.5. Controls: the diagnosis off (eager) gives
# the same full-depth picks on six prompts; a fresh session per prompt gives the same lines as the
# shared, reset session on two prompts. Verdicts by t58_sum.py against t58_contract.json.
# usage: t58_run.sh <astral binary> <package dir>
set -u
source "$HOME/inkling-lab-v3/env.sh"
AST="${1:?binary}"; PKG="${2:?package dir}"
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; A4="$MODELS/varloop-native"
PY="$LAB/venv/bin/python"; T="$PKG/tools/t58"
T21=$(cat "$LAB/runs/t21/LATEST")
O="$LAB/runs/t58/$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O"; echo "$O" > "$LAB/runs/t58/LATEST"
st() { echo "$(date -u +%FT%TZ) $1 rc=$2" >> "$O/STATUS"; }
guard || { st guard-start 3; exit 3; }
st guard-start 0
sha256sum "$AST" > "$O/identity.txt"
"$PY" -I "$T/t58_prompts.py" "$T21/ids.json" "$O" > "$O/prompts.log" 2>&1; st prompts $?
export ASTRAL_LS_OMEGA=0.1,0.2,0.3,0.5
for m in a4 a1; do
  M=$A1; [ $m = a4 ] && M=$A4
  ASTRAL_LS_DIAG=1 "$AST" ls-diag "$M" list "$O/manifest.txt" > "$O/$m.jsonl" 2> "$O/$m.log"; st "ls-$m" $?
done
ASTRAL_NO_GRAPH=1 "$AST" ls-diag "$A4" list "$O/ctl.txt" > "$O/a4.off.jsonl" 2> "$O/a4.off.log"; st ctl-off $?
while read -r name first gen f; do
  ASTRAL_LS_DIAG=1 ASTRAL_LS_GEN=$gen "$AST" ls-diag "$A4" "$first" @"$f" > "$O/a4.fresh.$name.jsonl" 2> "$O/a4.fresh.$name.log"; st "ctl-fresh-$name" $?
done < "$O/fresh.txt"
guard; st guard-end $?
"$PY" -I "$T/t58_sum.py" "$O" "$T/t58_contract.json" > "$O/verdict.txt" 2>&1; st sum $?
echo DONE >> "$O/STATUS"
cat "$O/verdict.txt"
