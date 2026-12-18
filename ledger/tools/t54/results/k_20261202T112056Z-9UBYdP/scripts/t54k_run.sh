#!/usr/bin/env bash
# T54 step 2 (t54k_contract.json): the C1K end-to-end gate. selftest and t45_sha on the C1K
# executable, then every case in both arms (ASTRAL_DF2_C1K 0 / 0.75; 3 runs each, adaptive
# policy, k 7, new seed) and the frozen verdict of t54k_sum.py.
# usage: t54k_run.sh ASTRAL_C1K_EXECUTABLE T54_RUN_DIR
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
AST=${1:?astral executable built from t54-c1k}; T54R=${2:?T54 run directory with inputs/}
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; DF2="$MODELS/dflash2"
PY="$LAB/venv/bin/python"; C="$TOOLS/t54k_contract.json"
R="$LAB/runs/t54k"
mkdir -p "$R" || exit 1
O=$(mktemp -d "$R/$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX") || exit 1
echo "$O" > "$R/LATEST" || exit 1
echo "$O"
[ -x "$AST" ] || { echo "missing $AST" >&2; exit 1; }
guard || exit 3
mkdir -p "$O/scripts" "$O/gen" || exit 1
cp "$C" "$TOOLS/t54k_run.sh" "$TOOLS/t54k_sum.py" "$O/scripts/" || exit 1
sha256sum "$AST" "$C" "$TOOLS/t54k_run.sh" "$TOOLS/t54k_sum.py" > "$O/identity.txt" || exit 1
"$PY" -I "$TOOLS/t54k_sum.py" inputs "$C" "$T54R/inputs" > "$O/inputs.txt" 2>&1 || { cat "$O/inputs.txt"; exit 1; }
"$AST" selftest > "$O/selftest.txt" 2>&1; echo $? > "$O/selftest.rc"
echo "selftest rc=$(cat "$O/selftest.rc") $(grep -c 'astral_df2_select' "$O/selftest.txt") df2_select lines, $(tail -1 "$O/selftest.txt")" | tee -a "$O/STATUS"
ASTRAL_T45_CANDIDATE="$AST" ASTRAL_NUMERIC_RUN_ROOT="$O/numeric" bash "$TOOLS/../t45/t45_sha.sh" > "$O/t45_sha.txt" 2>&1; echo $? > "$O/t45_sha.rc"
echo "t45_sha rc=$(cat "$O/t45_sha.rc") $(tail -1 "$O/t45_sha.txt")" | tee -a "$O/STATUS"
clean() { while IFS= read -r v; do case "$v" in ASTRAL_*) unset "$v";; esac; done < <(compgen -A export); }
plan=$("$PY" -I "$TOOLS/t54k_sum.py" plan "$C") || exit 1
# Timed runs: nothing else runs on the GPU or the CPU meanwhile.
while read -r name g t tp seed n k chk a1 r1 a2 r2; do
  for pair in "$a1 $r1" "$a2 $r2"; do
    read -r arm rho <<< "$pair"
    f="$O/gen/${name}_$arm"
    ( clean; export ASTRAL_SPEC_REPS=3 ASTRAL_SAMPLE="$t,$tp,$seed" ASTRAL_DF2_C1K="$rho"
      [ "$chk" = 1 ] || export ASTRAL_SPEC_NO_CHECK=1
      "$AST" spec-generate "$A1" "$DF2" "$k" "$n" "@$T54R/inputs/$g.ids" ) > "$f.txt" 2>&1
    r=$?; echo "$r" > "$f.rc"
    echo "gen ${name}_$arm rc=$r $(grep '^run ' "$f.txt" | sed -E 's/.*= ([0-9.]+) tok\/s; ([0-9]+) rounds.*/\1 \2/' | tr '\n' ' ')" | tee -a "$O/STATUS"
  done
done <<< "$plan"
guard || exit 3
"$PY" -I "$TOOLS/t54k_sum.py" sum "$C" "$O" > "$O/summary.txt" 2>&1; r=$?
echo "sum rc=$r" | tee -a "$O/STATUS"
cat "$O/summary.txt"
echo DONE >> "$O/STATUS"
exit $r
