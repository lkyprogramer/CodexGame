#!/usr/bin/env bash
# T55 W: fixed-k round costs, k7 and burst round logs (DFlash2 chances), plain step cost, per context
# bucket and draft, on one executable; then t55w_sum.py applies the frozen decisions.
# usage: t55w_run.sh ASTRAL_EXECUTABLE
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
AST=${1:?astral executable}
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"
PY="$LAB/venv/bin/python"; C="$TOOLS/t55w_contract.json"
R="$LAB/runs/t55"
mkdir -p "$R" || exit 1
O=$(mktemp -d "$R/$(date -u +%Y%m%dT%H%M%SZ)-w-XXXXXX") || exit 1
echo "$O" > "$R/LATEST"; echo "$O"
[ -x "$AST" ] || { echo "missing $AST" >&2; exit 1; }
guard || exit 3
mkdir -p "$O/scripts" "$O/out" "$O/log" || exit 1
cp "$C" "$TOOLS"/t55w_*.py "$TOOLS/t55w_run.sh" "$O/scripts/" || exit 1
sha256sum "$AST" "$C" "$TOOLS"/t55w_*.py "$TOOLS/t55w_run.sh" > "$O/identity.txt" || exit 1
W2=$(cat "$LAB/runs/w2/LATEST")/t13
"$PY" -I "$TOOLS/t55w_plan.py" "$C" "$O" "$W2" "$LAB/runs/t17/inputs/ids.json" || exit 1
kv8=$("$PY" -I -c 'import json, sys; print(" ".join(b["id"] for b in json.load(open(sys.argv[1]))["buckets"] if b.get("kv8")))' "$C") || exit 1
clean() { while IFS= read -r v; do case "$v" in ASTRAL_*) unset "$v";; esac; done < <(compgen -A export); }
while IFS=$'\t' read -r name phase b i d k pol n chk ch; do
  dir="$MODELS/dflash2"; [ "$d" = dsp ] && dir="$MODELS/inkling-native"
  ( clean; export ASTRAL_SPEC_REPS=1 ASTRAL_SPEC_LOG="$O/log/$name.jsonl"
    [ "$pol" = fixed ] && export ASTRAL_SPEC_FIXED=1
    [ "$chk" = 1 ] || export ASTRAL_SPEC_NO_CHECK=1
    [ "$ch" = 1 ] && export ASTRAL_SPEC_LOG_CHANCE=1
    [[ " $kv8 " == *" $b "* ]] && export ASTRAL_KV8=1
    "$AST" spec-generate "$A1" "$dir" "$k" "$n" "@$O/inputs/${b}_$i.ids" ) > "$O/out/$name.txt" 2>&1
  r=$?; echo "$r" > "$O/out/$name.rc"
  echo "$name rc=$r $(grep -m1 '^run 0' "$O/out/$name.txt" | grep -oE 'decode [0-9]+ tok in [0-9.]+ s = [0-9.]+ tok/s; [0-9]+ rounds')" >> "$O/STATUS"
done < "$O/plan.tsv"
guard || exit 3
"$PY" -I "$TOOLS/t55w_sum.py" "$O" "$C" > "$O/summary.txt" 2>&1
echo "sum rc=$?" | tee -a "$O/STATUS"
tail -12 "$O/summary.txt"
echo DONE >> "$O/STATUS"
