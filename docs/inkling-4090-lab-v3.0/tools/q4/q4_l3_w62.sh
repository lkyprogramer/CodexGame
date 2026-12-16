#!/usr/bin/env bash
# L3 step 0 (v3.0.452): per-boundary cost of a persistent kernel (atomic grid barrier, cooperative grid.sync, flag hand-off)
# against the CUDA graph's per-kernel cost, on this card. A microbench only: no engine change, no production contact (stopped).
# usage (from $LAB): bash scratch/q4_l3_w62.sh
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/l3_w62"; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
[ "$(systemctl is-active openclaw-qwen38-next.service)" = active ] && { log "production is running: not touching the GPU"; exit 1; }
guard > "$Q/guard_before.txt" 2>&1 || { log "guard rc=3 before"; exit 3; }
nice /usr/local/cuda-12.3/bin/nvcc -O3 -arch=sm_89 -o "$Q/l3_barrier" "$LAB/scratch/l3_barrier.cu" > "$Q/build.txt" 2>&1 || { log "build failed"; exit 1; }
used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB used)"; exit 1; }
for r in 1 2 3; do timeout 300 "$Q/l3_barrier" > "$Q/MB_r$r.jsonl" 2>&1; log "run $r rc=$?"; done
guard > "$Q/guard_after.txt" 2>&1 || { log "guard rc=3 after"; exit 3; }
log "W62_DONE"
