#!/usr/bin/env bash
# L1 window 19 (v3.0.427): l1_head_nv_bench.cu (the LM head as NVFP4, B class) against the deployed Q8_0 kernels; compiled against
# the fork's kernels-src at the build checkout. Production is stopped for the run and started at the end; the driver guard runs before and after.
# usage (from $LAB): (setsid bash scratch/q4_l1_w19.sh [run dir name, default l1_w19] > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/${1:-l1_w19}"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PROD=openclaw-qwen38-next.service
cd "$LAB" || exit 1
cp scratch/l1_head_nv_bench.cu "$Q/" || exit 1
log "kernels-src $(git -C src/q4m0 rev-parse HEAD)"
nice -n 19 "$LAB/toolchains/cuda-12.8/bin/nvcc" -O3 -arch=sm_89 -I src/q4m0/crates/kernels-src/cu -o "$Q/bench" "$Q/l1_head_nv_bench.cu" > "$Q/nvcc.txt" 2>&1
log "nvcc rc=$? $(grep -c -i error "$Q/nvcc.txt") error lines"
[ -x "$Q/bench" ] || exit 1
GUARD_BAD=0
finish() {
  if [ "$GUARD_BAD" = 0 ]; then sudo -n /usr/bin/systemctl start "$PROD"; log "prod start rc=$? ($(systemctl is-active "$PROD"))"
  else log "guard failed: production left stopped"; fi
}
g() { guard > "$Q/guard_$1.txt" 2>&1 || { GUARD_BAD=1; log "guard rc=3 at $1"; exit 3; }; }
g before
trap finish EXIT
sudo -n /usr/bin/systemctl stop "$PROD"; log "prod stop rc=$?"
for i in $(seq 90); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
log "GPU after stop: $(nvidia-smi --query-gpu=memory.used,clocks.sm,temperature.gpu,power.draw --format=csv,noheader)"
timeout 600 "$Q/bench" > "$Q/MB_head_nv.jsonl" 2>&1; log "bench rc=$? $(wc -l < "$Q/MB_head_nv.jsonl") lines"
g after
log "L1_W19_DONE"
