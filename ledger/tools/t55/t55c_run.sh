#!/usr/bin/env bash
# T55 step 2 (t55c_contract.json): the chance-window policy against burst on greedy DFlash2
# requests. Unit test and t45_sha on the chance-policy tree / executable, then every case in both
# arms (3 runs each, round logs kept) and the frozen verdict of t55c_sum.py.
# usage: t55c_run.sh ASTRAL_CHANCE_EXECUTABLE SOURCE_TREE
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
AST=${1:?astral executable built from t55-chance-policy}; TREE=${2:?the built source tree}
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; DF2="$MODELS/dflash2"
PY="$LAB/venv/bin/python"; C="$TOOLS/t55c_contract.json"
R="$LAB/runs/t55c"
mkdir -p "$R" || exit 1
O=$(mktemp -d "$R/$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX") || exit 1
echo "$O" > "$R/LATEST" || exit 1
echo "$O"
[ -x "$AST" ] || { echo "missing $AST" >&2; exit 1; }
guard || exit 3
mkdir -p "$O/scripts" "$O/gen" || exit 1
cp "$C" "$TOOLS/t55c_run.sh" "$TOOLS/t55c_sum.py" "$O/scripts/" || exit 1
{ sha256sum "$AST" "$C" "$TOOLS/t55c_run.sh" "$TOOLS/t55c_sum.py"; git -C "$TREE" rev-parse HEAD; git -C "$TREE" status --short; } > "$O/identity.txt" 2>&1 || exit 1
W2=$(cat "$LAB/runs/w2/LATEST")/t13
"$PY" -I "$TOOLS/t55c_sum.py" inputs "$C" "$O" "$W2" "$LAB/runs/t17/inputs/ids.json" > "$O/inputs.txt" 2>&1 || { cat "$O/inputs.txt"; exit 1; }
( cd "$TREE" && export ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" && nice -n 10 cargo test --release -p astral-model chance_window ) > "$O/unit.txt" 2>&1; echo $? > "$O/unit.rc"
echo "unit rc=$(cat "$O/unit.rc") $(grep -E '^test result' "$O/unit.txt" | head -1)" | tee -a "$O/STATUS"
ASTRAL_T45_CANDIDATE="$AST" ASTRAL_NUMERIC_RUN_ROOT="$O/numeric" bash "$TOOLS/../t45/t45_sha.sh" > "$O/t45_sha.txt" 2>&1; echo $? > "$O/t45_sha.rc"
echo "t45_sha rc=$(cat "$O/t45_sha.rc") $(tail -1 "$O/t45_sha.txt")" | tee -a "$O/STATUS"
clean() { while IFS= read -r v; do case "$v" in ASTRAL_*) unset "$v";; esac; done < <(compgen -A export); }
plan=$("$PY" -I "$TOOLS/t55c_sum.py" plan "$C") || exit 1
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
"$PY" -I "$TOOLS/t55c_sum.py" sum "$C" "$O" > "$O/summary.txt" 2>&1; r=$?
echo "sum rc=$r" | tee -a "$O/STATUS"
cat "$O/summary.txt"
echo DONE >> "$O/STATUS"
exit $r
