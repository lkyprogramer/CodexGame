#!/usr/bin/env bash
# v3.0.464: pa_ring.py over the lab pi runs with lookup off (aggregates only); out: runs/q4/ring/<run>.txt
set -u
cd "$HOME/inkling-lab-v3/runs/q4/pa" || exit 1
O="$HOME/inkling-lab-v3/runs/q4/ring"; mkdir -p "$O"; rm -f "$O/done.txt" "$O/.txt"
for d in ab_g_off ab_s_off ab2_s_off r3 r2; do
  nice -n 19 python3 -IB "$HOME/inkling-lab-v3/scratch/pa_ring.py" "$d" > "$O/$d.txt" 2>&1
done
echo RING_DONE > "$O/done.txt"
