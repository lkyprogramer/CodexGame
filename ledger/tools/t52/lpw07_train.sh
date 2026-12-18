#!/usr/bin/env bash
# T52 LPW07 H1 confirmation, training (lpw07_contract.json), committed before it runs: the sealed set's code golds in the
# 4090 sandbox (no model sees the set), then S11 and W31 for seeds 1, 2, 3 under the matched-problem protocol (R_L 1).
# usage: lpw07_train.sh GEN_DIR        (GEN_DIR: the COMPLETE LPW03 generation run with pairing.json)
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
GEN=${1:?generation run directory}
PY="$LAB/venv-train/bin/python"; M="$LAB/models/varloop-native"
O="$LAB/runs/t52/lpw07train_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" && echo "$O" > "$LAB/runs/t52/LATEST_LPW07_TRAIN" || exit 1
echo "$O"
grep -q "LPW03 teachers: COMPLETE" "$GEN/summary.txt" || { echo "generation not COMPLETE" | tee -a "$O/STATUS"; exit 1; }
guard > "$O/guard_before.txt" 2>&1 || exit 3
sha256sum "$TOOLS/lpw07_train.py" "$TOOLS/lpw07_train.sh" "$TOOLS/lpw03_train.py" "$TOOLS/lpw07_contract.json" "$TOOLS/lpw07_seal.json" "$TOOLS/lpw_model.py" \
  "$GEN/scored_r1.jsonl" "$GEN/scored_r3.jsonl" "$GEN/pairing.json" > "$O/identity.txt"
nice -n 10 "$PY" -I "$TOOLS/lpw07_gen.py" goldcheck > "$O/goldcheck.txt" 2>&1; echo "goldcheck rc=$? $(tail -1 "$O/goldcheck.txt")" | tee -a "$O/STATUS"
for s in 1 2 3; do
  "$PY" -I "$TOOLS/lpw07_train.py" plan "$GEN" $s > "$O/plan_s$s.json" 2>&1 || { echo "plan s$s failed" | tee -a "$O/STATUS"; exit 1; }
  for arm in S11 W31; do
    guard > /dev/null 2>&1 || { echo "guard rc=3 before $arm-s$s" | tee -a "$O/STATUS"; exit 3; }
    "$PY" -I "$TOOLS/lpw07_train.py" train "$M" "$GEN" $arm $s "$O/$arm-s$s" > "$O/$arm-s$s.log" 2>&1
    echo "$arm-s$s rc=$? $(grep '^RESULT' "$O/$arm-s$s.log")" | tee -a "$O/STATUS"
  done
done
guard > "$O/guard_after.txt" 2>&1 || exit 3
echo DONE >> "$O/STATUS"
