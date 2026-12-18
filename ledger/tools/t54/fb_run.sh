#!/usr/bin/env bash
# T54-FB (fb_contract.json): the merged fork main binary on sampled and greedy DFlash2 requests, both arms
# (ASTRAL_DF2_C1K=0 / default), one run each with the plain-decoding check and round logs; verdict by fb_sum.py.
# usage: fb_run.sh ASTRAL_EXECUTABLE
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
AST=${1:?the final executable}
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; DF2="$MODELS/dflash2"
PY="$LAB/venv/bin/python"; C="$TOOLS/fb_contract.json"; IN="$LAB/runs/t54/20261202T084843Z-agnCBF/inputs"
R="$LAB/runs/t54fb"; mkdir -p "$R" || exit 1
O=$(mktemp -d "$R/$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX") || exit 1
echo "$O" > "$R/LATEST" || exit 1
echo "$O"
[ -x "$AST" ] || { echo "missing $AST" >&2; exit 1; }
guard || exit 3
mkdir -p "$O/scripts" "$O/gen" || exit 1
cp "$C" "$TOOLS/fb_run.sh" "$TOOLS/fb_sum.py" "$O/scripts/" || exit 1
sha256sum "$AST" > "$O/executable.sha256" || exit 1
sha256sum "$AST" "$C" "$TOOLS/fb_run.sh" "$TOOLS/fb_sum.py" "$IN"/*.ids > "$O/identity.txt" || exit 1
clean() { while IFS= read -r v; do case "$v" in ASTRAL_*) unset "$v";; esac; done < <(compgen -A export); }
plan=$("$PY" -I "$TOOLS/fb_sum.py" plan "$C") || exit 1
while read -r name arm input sample envs; do
  f="$O/gen/${name}_$arm"
  ( clean; export ASTRAL_SPEC_REPS=1 ASTRAL_SPEC_LOG="$f.rounds.jsonl"
    [ "$sample" != - ] && export ASTRAL_SAMPLE="$sample"
    for e in $envs; do export "$e"; done
    "$AST" spec-generate "$A1" "$DF2" 7 512 "@$IN/$input.ids" ) > "$f.txt" 2>&1
  r=$?; echo "$r" > "$f.rc"
  echo "gen ${name}_$arm rc=$r $(grep -oE '= [0-9.]+ tok/s; [0-9]+ rounds' "$f.txt" | head -1) $(grep -oE 'first [0-9]+ / [0-9]+' "$f.txt")" | tee -a "$O/STATUS"
done <<< "$plan"
guard || exit 3
"$PY" -I "$TOOLS/fb_sum.py" sum "$C" "$O" > "$O/summary.txt" 2>&1; r=$?
echo "sum rc=$r" | tee -a "$O/STATUS"
cat "$O/summary.txt"
echo DONE >> "$O/STATUS"
exit $r
