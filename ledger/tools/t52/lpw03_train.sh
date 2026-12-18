#!/usr/bin/env bash
# T52 LPW03 first-round training (lpw03_contract.json): plan, then E-S11 and E-W31 one after the other (R_L 1).
# usage: lpw03_train.sh GEN_DIR        (GEN_DIR: a COMPLETE lpw03_gen.sh run with pairing.json)
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
GEN=${1:?generation run directory}
PY="$LAB/venv-train/bin/python"; M="$LAB/models/varloop-native"
O="$LAB/runs/t52/train_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" && echo "$O" > "$LAB/runs/t52/LATEST_TRAIN" || exit 1
echo "$O"
grep -q "LPW03 teachers: COMPLETE" "$GEN/summary.txt" || { echo "generation not COMPLETE" | tee -a "$O/STATUS"; exit 1; }
guard > "$O/guard_before.txt" 2>&1 || exit 3
sha256sum "$TOOLS/lpw03_train.py" "$TOOLS/lpw03_train.sh" "$TOOLS/lpw03_contract.json" "$TOOLS/lpw_model.py" "$GEN/scored_r1.jsonl" "$GEN/scored_r3.jsonl" "$GEN/pairing.json" > "$O/identity.txt"
"$PY" -I "$TOOLS/lpw03_train.py" plan "$GEN" > "$O/plan.json" 2>&1 || { echo "plan failed" | tee -a "$O/STATUS"; exit 1; }
for arm in E-S11 E-W31; do
  guard > /dev/null 2>&1 || { echo "guard rc=3 before $arm" | tee -a "$O/STATUS"; exit 3; }
  "$PY" -I "$TOOLS/lpw03_train.py" train "$M" "$GEN" "$arm" "$O/$arm" > "$O/$arm.log" 2>&1
  echo "$arm rc=$? $(grep '^RESULT' "$O/$arm.log")" | tee -a "$O/STATUS"
done
guard > "$O/guard_after.txt" 2>&1 || exit 3
echo DONE >> "$O/STATUS"
