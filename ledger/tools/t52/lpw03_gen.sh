#!/usr/bin/env bash
# LPW03 branch E teacher generation (teacher_contract.json, runner amendment v3.0.85), committed before it runs.
# 1. guard; identity.json (lpw03_gen.py identity) and script / contract SHA-256 (identity.txt).
# 2. The token-ids executable must pass t45_sha.sh first (as in T0).
# 3. R1 then R3: lpw03_gen.py gen (train 1,024 + dev 128; budget guard 7,200 s of main-request wall clock).
# 4. guard; score in the sandbox (CPU, nice); check -> summary.txt.
# usage: lpw03_gen.sh ASTRAL_TOKEN_IDS_EXECUTABLE FORK_COMMIT     (LPW03_GEN_RUN_DIR=<run> resumes a run)
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
AST=${1:?astral executable with return_token_ids}; FORK=${2:?fork commit of the executable}
MODEL="$MODELS/varloop-native"; HF="$LAB/venv-train/bin/python"
O="${LPW03_GEN_RUN_DIR:-$LAB/runs/t52/gen_$(date -u +%Y%m%dT%H%M%SZ)}"
mkdir -p "$O" && echo "$O" > "$LAB/runs/t52/LATEST_GEN" || exit 1
echo "$O"
[ -x "$AST" ] || { echo "missing $AST" >&2; exit 1; }
guard || exit 3
if [ ! -f "$O/identity.json" ]; then
  sha256sum "$AST" "$TOOLS/lpw03_gen.py" "$TOOLS/lpw03_gen.sh" "$TOOLS/lpw_data2.py" "$TOOLS/teacher_contract.json" "$TOOLS/data_contract.json" > "$O/identity.txt"
  "$HF" -I -c 'import torch, transformers; print("torch", torch.__version__, "transformers", transformers.__version__)' >> "$O/identity.txt" 2>&1
  "$HF" -I "$TOOLS/lpw03_gen.py" identity "$AST" "$FORK" "$MODEL" "$O" > "$O/identity.log" 2>&1 || { cat "$O/identity.log"; exit 1; }
  ASTRAL_T45_CANDIDATE="$AST" ASTRAL_NUMERIC_RUN_ROOT="$O/numeric" bash "$TOOLS/../t45/t45_sha.sh" > "$O/t45_sha.out" 2>&1
  r=$?; echo "t45_sha rc=$r $(tail -2 "$O/t45_sha.out" | tr '\n' ' ')" | tee -a "$O/STATUS"
  [ "$r" = 0 ] || { rm -f "$O/identity.json"; echo "token-ids executable failed t45_sha; generation stops" | tee -a "$O/STATUS"; exit 1; }
fi
t0=$(date +%s)
for r in 1 3; do
  "$HF" -I "$TOOLS/lpw03_gen.py" gen "$AST" "$MODEL" "$O" "$r" >> "$O/gen_r$r.log" 2>&1
  rc=$?; echo "gen R$r rc=$rc $(( $(date +%s) - t0 )) s" | tee -a "$O/STATUS"
  [ "$rc" = 2 ] && { echo "budget stop: 7,200 s reached" | tee -a "$O/STATUS"; break; }
  [ "$rc" = 0 ] || exit 1
done
guard || exit 3
nice -n 10 "$HF" -I "$TOOLS/lpw03_gen.py" score "$O" > "$O/score.log" 2>&1
echo "score rc=$?" | tee -a "$O/STATUS"
"$HF" -I "$TOOLS/lpw03_gen.py" check "$O" > "$O/summary.txt" 2>&1
echo "check rc=$? $(tail -1 "$O/summary.txt")" | tee -a "$O/STATUS"
cat "$O/summary.txt"
echo DONE >> "$O/STATUS"
