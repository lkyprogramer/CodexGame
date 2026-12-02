#!/usr/bin/env bash
# T54: sampled DFlash2 paths (ASTRAL_SPEC_FIXED, k = 7), the all-row verify dump with the DFlash2
# candidates of every round, the CPU analysis per group (verify rows deleted afterwards) and the
# frozen gate of t54_contract.json.
# usage: t54_run.sh ASTRAL_EXECUTABLE TASKS_DIR TINY_JSON
# T54_ONLY="p00_s1 ..." restricts the cases (plumbing smoke only; its summary is INVALID by design).
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
AST=${1:?astral executable}; TASKS=${2:?benchmark tasks directory}; TINY=${3:?tiny.json}
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; DF2="$MODELS/dflash2"
PY="$LAB/venv/bin/python"; HF="$LAB/venv-train/bin/python"
C="$TOOLS/t54_contract.json"
R="$LAB/runs/t54"
mkdir -p "$R" || exit 1
O=$(mktemp -d "$R/$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX") || exit 1
if [ -z "${T54_ONLY:-}" ]; then echo "$O" > "$R/LATEST" || exit 1; else echo "smoke: $T54_ONLY" > "$O/SMOKE"; fi
echo "$O"
[ -x "$AST" ] || { echo "missing $AST" >&2; exit 1; }
guard || exit 3
mkdir -p "$O/scripts" "$O/gen" "$O/dump" || exit 1
cp "$C" "$TOOLS"/t54_*.py "$TOOLS/t54_run.sh" "$O/scripts/" || exit 1
sha256sum "$AST" "$C" "$TOOLS"/t54_*.py "$TOOLS/t54_run.sh" > "$O/identity.txt" || exit 1
clean() { while IFS= read -r v; do case "$v" in ASTRAL_*) unset "$v";; esac; done < <(compgen -A export); }
W2=$(cat "$LAB/runs/w2/LATEST")/t13
"$HF" -I "$TOOLS/t54_inputs.py" prompts "$C" "$O" "$W2" "$TASKS" "$TINY" "$LAB/runs/t17/inputs" "$MODELS/inkling-native" > "$O/prompts.log" 2>&1 \
  || { echo "prompts failed"; tail -5 "$O/prompts.log"; exit 1; }
cat "$O/prompts.log"
plan=$("$PY" -I -c 'import json, sys
c = json.load(open(sys.argv[1]))
for fam in ("chat", "tool", "long"):
    for g in c["groups"][fam]["names"]:
        for s in c["settings"]:
            print(g, s["id"], s["temperature"], s["top_p"], c["seed"], c["generate_tokens"], c["draft"]["k"])' "$C") || exit 1
# Generation: the round log's milliseconds are a timing, so nothing else runs meanwhile.
while read -r g sid t tp seed n k; do
  name="${g}_${sid}"
  if [ -n "${T54_ONLY:-}" ] && [[ " $T54_ONLY " != *" $name "* ]]; then continue; fi
  ( clean; export ASTRAL_SPEC_FIXED=1 ASTRAL_SPEC_NO_CHECK=1 ASTRAL_SPEC_REPS=1 ASTRAL_SAMPLE="$t,$tp,$seed" ASTRAL_SPEC_LOG="$O/gen/$name.rounds.jsonl"
    "$AST" spec-generate "$A1" "$DF2" "$k" "$n" "@$O/inputs/$g.ids" ) > "$O/gen/$name.txt" 2>&1
  r=$?; echo "$r" > "$O/gen/$name.rc"
  echo "gen $name rc=$r $(grep -m1 '^run 0' "$O/gen/$name.txt")" | tee -a "$O/STATUS"
done <<< "$plan"
guard || exit 3
"$PY" -I "$TOOLS/t54_inputs.py" manifest "$C" "$O" > "$O/manifest.log" 2>&1
echo "manifest rc=$?" | tee -a "$O/STATUS"
# Dump per group; the previous group's analysis runs meanwhile and deletes its verify rows.
apid=""
for m in "$O"/man/*.tsv; do
  [ -e "$m" ] || break
  g=$(basename "$m" .tsv)
  ( clean; export ASTRAL_SPEC_FIXED=1 ASTRAL_DUMP_VERIFY_ALL_ROWS=1 ASTRAL_DUMP_DF2=1
    "$AST" dump-verify-logits "$A1" "$DF2" 7 "$m" "$O/dump/$g" ) > "$O/dump/$g.log" 2>&1
  echo "dump $g rc=$?" | tee -a "$O/STATUS"
  if [ -n "$apid" ]; then wait "$apid"; fi
  ( "$PY" -I "$TOOLS/t54_analyze.py" "$O" "$g" "$DF2/model.safetensors" "$C" > "$O/analyze_$g.log" 2>&1
    echo "analyze $g rc=$? $(tr '\n' ' ' < "$O/analyze_$g.log" | cut -c1-400)" >> "$O/STATUS"
    rm -f "$O/dump/$g/rows/"*.f32 ) &
  apid=$!
done
wait
guard || exit 3
"$PY" -I "$TOOLS/t54_sum.py" "$O" "$C" > "$O/summary.txt" 2>&1
echo "sum rc=$?" | tee -a "$O/STATUS"
tail -3 "$O/summary.txt"
echo DONE >> "$O/STATUS"
