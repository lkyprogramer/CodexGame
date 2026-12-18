#!/usr/bin/env bash
# L4 window 40 (v3.0.436): window 38 bench round 3: sign masks by plain integer ops instead of the emulated __vcmpne4 /
# __vsub4 (same bytes; FAST), with R / P per matrix; ncu of the deployed kernel and f_r2p2 (--set full), production stopped.
# usage (from $LAB): (setsid bash scratch/q4_l4_w40.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/l4_w40"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PROD=openclaw-qwen38-next.service
cd "$LAB" || exit 1
NV="$LAB/toolchains/cuda-12.8/bin/nvcc"; CU="$LAB/src/q4m0/crates/kernels-src/cu"
log "src $(git -C "$LAB/src/q4m0" rev-parse --short HEAD)"
nice "$NV" -O3 -arch=sm_89 -I "$CU" -o "$Q/bench" scratch/l4_iq_dq2_bench.cu > "$Q/nvcc.txt" 2>&1 || { log "nvcc failed"; exit 1; }
log "built"
GUARD_BAD=0
finish() {
  if [ "$GUARD_BAD" = 0 ]; then sudo -n /usr/bin/systemctl start "$PROD"; log "prod start rc=$? ($(systemctl is-active "$PROD"))"
  else log "guard failed: production left stopped"; fi
}
g() { guard > "$Q/guard_$1.txt" 2>&1 || { GUARD_BAD=1; log "guard rc=3 at $1"; exit 3; }; }
trap finish EXIT
g pre
sudo -n /usr/bin/systemctl stop "$PROD"; log "prod stop rc=$?"
sleep 3
nvidia-smi --query-gpu=memory.used,temperature.gpu,clocks.sm --format=csv,noheader > "$Q/smi_pre.txt" 2>&1
"$Q/bench" all > "$Q/B.jsonl" 2>&1; log "bench rc=$?"
sudo -n /usr/local/cuda-12.3/bin/ncu --clock-control none --cache-control none --set full -k regex:dq --launch-count 16 "$Q/bench" f_r2p2 once > "$Q/N_full.txt" 2>&1; log "ncu rc=$?"
g post
log "done"
