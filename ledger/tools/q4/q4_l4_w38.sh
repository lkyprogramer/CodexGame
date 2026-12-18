#!/usr/bin/env bash
# L4 window 38 (v3.0.436): routed-expert IQ3_S dq GEMV variants at verify shapes (l4_iq_dq2_bench.cu), production stopped.
# usage (from $LAB): (setsid bash scratch/q4_l4_w38.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/l4_w38"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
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
"$Q/bench" > "$Q/B.jsonl" 2>&1; log "bench rc=$?"
g post
log "done"
