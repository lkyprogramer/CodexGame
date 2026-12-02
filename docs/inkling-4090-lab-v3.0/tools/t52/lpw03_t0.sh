#!/usr/bin/env bash
# LPW03 T0 calibration (teacher_contract.json t0_calibration), committed before it runs.
# 1. The token-ids executable (fork t52-token-ids cherry-picked onto main) must pass t45_sha.sh first.
# 2. Engine, branch E settings, R1 then R3 (16 problems; speed, finish, token ids, prompt ids vs HF).
# 3. HF N-B0 at R1 then R3, one process per depth (a cache check, b speed with the 9-minute guard,
#    d drift on the engine R3 trajectories at R3).
# 4. lpw03_t0.py report: gates, projections and the branch of the frozen rule.
# usage: lpw03_t0.sh ASTRAL_TOKEN_IDS_EXECUTABLE
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
AST=${1:?astral executable with return_token_ids}
MODEL="$MODELS/varloop-native"; HF="$LAB/venv-train/bin/python"
O="$LAB/runs/t52/t0_$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$O" && echo "$O" > "$LAB/runs/t52/LATEST_T0" || exit 1
echo "$O"
[ -x "$AST" ] || { echo "missing $AST" >&2; exit 1; }
guard || exit 3
{ sha256sum "$AST" "$TOOLS/lpw03_t0.py" "$TOOLS/lpw03_t0.sh" "$TOOLS/lpw_model.py" "$TOOLS/lpw_data2.py" "$TOOLS/teacher_contract.json" "$TOOLS/data_contract.json"
  "$HF" -I -c 'import torch, transformers; print("torch", torch.__version__, "transformers", transformers.__version__)'; } > "$O/identity.txt" 2>&1
cat "$O/identity.txt"
t0=$(date +%s)
ASTRAL_T45_CANDIDATE="$AST" ASTRAL_NUMERIC_RUN_ROOT="$O/numeric" bash "$TOOLS/../t45/t45_sha.sh" > "$O/t45_sha.out" 2>&1
r=$?; echo "t45_sha rc=$r $(tail -2 "$O/t45_sha.out" | tr '\n' ' ')" | tee -a "$O/STATUS"
[ "$r" = 0 ] || { echo "token-ids executable failed t45_sha; T0 stops" | tee -a "$O/STATUS"; exit 1; }
for r in 1 3; do
  "$HF" -I "$TOOLS/lpw03_t0.py" engine "$AST" "$MODEL" "$O" "$r" > "$O/engine_r$r.log" 2>&1
  echo "engine R$r rc=$? $(( $(date +%s) - t0 )) s" | tee -a "$O/STATUS"
done
guard || exit 3
for r in 1 3; do
  "$HF" -I "$TOOLS/lpw03_t0.py" hf "$MODEL" "$O" "$r" > "$O/hf_r$r.log" 2>&1
  echo "hf R$r rc=$? $(( $(date +%s) - t0 )) s" | tee -a "$O/STATUS"
done
guard || exit 3
"$HF" -I "$TOOLS/lpw03_t0.py" report "$O" > "$O/report.txt" 2>&1
echo "report rc=$? total $(( $(date +%s) - t0 )) s" | tee -a "$O/STATUS"
cat "$O/report.txt"
echo DONE >> "$O/STATUS"
