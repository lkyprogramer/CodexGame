#!/usr/bin/env bash
# Collect T50's nine standalone plain-decode timings into the current run directory.
# usage: t50_cost.sh PYTHON ASTRAL MODEL CORPUS_JSON OUTPUT_DIR
set -euo pipefail
PY=$1; AST=$2; MODEL=$3; CORPUS=$4; OUT=$5
TOOLS=$(cd "$(dirname "$0")" && pwd)
O="$OUT/cost"
mkdir "$O" || { echo "T50 cost requires a new output directory: $O" >&2; exit 2; }
"$PY" -I -c '
import json, pathlib, sys
ids = json.loads(pathlib.Path(sys.argv[1]).read_text())[200000:201000]
if len(ids) != 1000 or any(type(t) is not int or not 0 <= t < 2**32 for t in ids):
    sys.exit("T50 cost requires 1000 unsigned token IDs at corpus offset 200000")
print(" ".join(map(str, ids)))
' "$CORPUS" > "$O/input.ids" 2> "$O/input.log"
printf 'rep\tsampling\trc\tvalidation_rc\n' > "$O/stages.tsv"
rc=0
for rep in 1 2 3; do
  for sampling in 0,1.0,1 1.0,1.0,1 1.0,0.9,1; do
    stem="$O/$rep.$sampling"
    child_rc=0; validation_rc=0
    ASTRAL_SAMPLE="$sampling" "$AST" generate "$MODEL" 256 "@$O/input.ids" > "$stem.log" 2>&1 || child_rc=$?
    "$PY" -I "$TOOLS/../t53/t53_validate.py" plain "$stem.log" 1000 256 > "$stem.check.txt" 2>&1 || validation_rc=$?
    printf '%s\t%s\t%s\t%s\n' "$rep" "$sampling" "$child_rc" "$validation_rc" >> "$O/stages.tsv"
    if (( child_rc == 0 && validation_rc == 0 )); then
      timing=$(cat "$stem.check.txt")
      printf 'cost %s %s %s\n' "$rep" "$sampling" "${timing#*; }" >> "$O/summary.pending"
    else
      printf 'T50 cost rep=%s sampling=%s rc=%s validation_rc=%s\n' "$rep" "$sampling" "$child_rc" "$validation_rc" >&2
      rc=1
    fi
  done
done
(( rc == 0 )) || exit "$rc"
mv "$O/summary.pending" "$O/summary.txt"
cat "$O/summary.txt"
