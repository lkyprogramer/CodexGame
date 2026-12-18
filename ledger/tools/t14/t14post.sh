#!/usr/bin/env bash
set -euo pipefail
source "$HOME/inkling-lab-v3/env.sh"
O=$(cat "$LAB/runs/t14/LATEST")
STREAM_REPORT=${STREAM_REPORT:-$LAB/src/astral/bench/llamacpp_compare/stream_report.py}
"$LAB/venv/bin/python" -I "$STREAM_REPORT" "$O"
cd "$O"
shopt -s nullglob
for f in pair_*.csv; do b=$(basename $f .csv); python3 ~/inkling-lab-v3/pkg/tools/paired_stats.py --input $f --output $b.json >/dev/null && echo "== $f" && head -c 900 $b.json; echo; done
echo "clock/temp:"; awk -F, '{print $4}' gpu.csv | sort | uniq -c | sort -rn | head -3; awk -F, '{print $5}' gpu.csv | sort -n | tail -1
