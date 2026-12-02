#!/usr/bin/env bash
# T55d (t55d_contract.json): held-out long-context check of the chance window against burst on greedy DFlash2
# requests, with the T55c executable (sha256 checked against the contract). Every case in both arms (3 runs each,
# round logs kept), then the frozen verdict of t55d_sum.py.
# usage: t55d_run.sh ASTRAL_CHANCE_EXECUTABLE
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
AST=${1:?the T55c executable}
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; DF2="$MODELS/dflash2"
PY="$LAB/venv/bin/python"; C="$TOOLS/t55d_contract.json"
R="$LAB/runs/t55d"
mkdir -p "$R" || exit 1
O=$(mktemp -d "$R/$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX") || exit 1
echo "$O" > "$R/LATEST" || exit 1
echo "$O"
[ -x "$AST" ] || { echo "missing $AST" >&2; exit 1; }
guard || exit 3
mkdir -p "$O/scripts" "$O/gen" || exit 1
cp "$C" "$TOOLS/t55d_run.sh" "$TOOLS/t55d_sum.py" "$TOOLS/t55c_sum.py" "$O/scripts/" || exit 1
{ sha256sum "$AST" "$C" "$TOOLS/t55d_run.sh" "$TOOLS/t55d_sum.py" "$TOOLS/t55c_sum.py"; } > "$O/identity.txt" 2>&1 || exit 1
sha256sum "$AST" > "$O/executable.sha256" || exit 1
"$PY" -I "$TOOLS/t55d_sum.py" inputs "$C" "$O" "$LAB/runs/t17/inputs/ids.json" > "$O/inputs.txt" 2>&1 || { cat "$O/inputs.txt"; exit 1; }
clean() { while IFS= read -r v; do case "$v" in ASTRAL_*) unset "$v";; esac; done < <(compgen -A export); }
plan=$("$PY" -I "$TOOLS/t55d_sum.py" plan "$C") || exit 1
# Timed runs: nothing else runs on the GPU or the CPU meanwhile.
while read -r name b i n kv8 a1 a2; do
  for arm in $a1 $a2; do
    f="$O/gen/${name}_$arm"
    ( clean; export ASTRAL_SPEC_REPS=3 ASTRAL_SPEC_NO_CHECK=1 ASTRAL_SPEC_LOG="$f.rounds.jsonl"
      [ "$arm" = chance ] && export ASTRAL_SPEC_POLICY=chance
      [ "$kv8" = 1 ] && export ASTRAL_KV8=1
      "$AST" spec-generate "$A1" "$DF2" 7 "$n" "@$O/inputs/$name.ids" ) > "$f.txt" 2>&1
    r=$?; echo "$r" > "$f.rc"
    echo "gen ${name}_$arm rc=$r $(grep '^run ' "$f.txt" | sed -E 's/.*= ([0-9.]+) tok\/s; ([0-9]+) rounds.*/\1 \2/' | tr '\n' ' ')" | tee -a "$O/STATUS"
  done
done <<< "$plan"
guard || exit 3
"$PY" -I "$TOOLS/t55d_sum.py" sum "$C" "$O" > "$O/summary.txt" 2>&1; r=$?
echo "sum rc=$r" | tee -a "$O/STATUS"
cat "$O/summary.txt"
echo DONE >> "$O/STATUS"
exit $r
