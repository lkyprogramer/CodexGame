#!/usr/bin/env bash
# Q4-20 step 0 (exploration only): stream vs CUDA graph gap of 1,074 small dependent kernels (tools/q4/graph_gap.cu).
# usage (from $LAB): (setsid bash scratch/q4_graph_gap.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/graph_gap"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
cd "$LAB" || exit 1
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
g before
used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB used)"; exit 1; }
nice -n 19 "$LAB/toolchains/cuda-12.8/bin/nvcc" -O2 -arch=sm_89 -o "$Q/graph_gap" scratch/graph_gap.cu > "$Q/build.log" 2>&1 || { log "build failed"; exit 1; }
timeout 300 "$Q/graph_gap" > "$Q/out.txt" 2>&1; log "run rc=$?"
g after
log "$(tr '\n' ';' < "$Q/out.txt")"
log "GAP_DONE"
