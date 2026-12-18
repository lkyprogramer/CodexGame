#!/usr/bin/env bash
# T52 LPW02 gap3 decisive control (v3.0.74): lpw02_gap3x.py with gap3x_contract.json. Runs next to the T52 modules on the 4090.
# usage: gap3x.sh <dir holding lpw_model.py, lpw02_gaps.py, lpw02_gap3x.py, gap3x_contract.json>
set -u
source "$HOME/inkling-lab-v3/env.sh"
D=${1:?module dir}; cd "$D" || exit 1
PY="$LAB/venv-train/bin/python"; M="$LAB/models/varloop-native"; I="$LAB/runs/t17/inputs/ids.json"; S="$LAB/runs/t52/lpw02_final/samples.json"
O="$LAB/runs/t52/lpw02_gap3x_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O"; echo "$O" > "$LAB/runs/t52/LATEST_GAP3X"
guard > "$O/guard_before.txt" 2>&1 || exit 3
{ sha256sum lpw02_gap3x.py lpw_model.py lpw02_gaps.py gap3x_contract.json "$S"; date -u +%FT%TZ; nvidia-smi --query-gpu=driver_version,memory.used --format=csv,noheader; } > "$O/identity.txt"
export LPW_CHUNK=4
timeout 1800 "$PY" -B lpw02_gap3x.py loc "$M" "$I" "$O/loc.json" > "$O/loc.txt" 2> "$O/loc.err"; rc=$?
echo "loc rc=$rc" > "$O/status.txt"
if [ $rc = 0 ]; then
  timeout 3600 "$PY" -B lpw02_gap3x.py main "$M" "$I" "$S" "$O/gap3x.json" > "$O/gap3x.txt" 2> "$O/gap3x.err"; rc=$?
  echo "main rc=$rc" >> "$O/status.txt"
fi
guard > "$O/guard_after.txt" 2>&1; echo "guard rc=$?" >> "$O/status.txt"; echo DONE >> "$O/status.txt"
exit $rc
