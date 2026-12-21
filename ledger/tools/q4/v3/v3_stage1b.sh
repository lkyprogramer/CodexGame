#!/usr/bin/env bash
# v3.0.488 V3 stage 1b: the expert bench with -DUNPACKED (production's unpacked dq3 grid at 15 more (L, R, P)) and the routing
# fix (a fresh pick that hits a recent launch's expert draws again as a fresh pick). Production keeps running; same idle rule.
# usage (from $LAB): (setsid bash scratch/v3/v3_stage1b.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
O="$LAB/scratch/v3"; echo $$ > "$O/pid"
R="$LAB/runs/q4/v3s1"; [ -d "$R" ] || exit 1
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$R/STATUS"; }
g() { guard > "$R/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
trap 'log STAGE1B_DONE' EXIT
g before_1b
P="$HOME/qwen4-prod"
python3 -IB - "$P/run.sh" "$R/rl.sh" <<'PY'
import sys
s = open(sys.argv[1]).read()
i = s.index('\nexec ')
open(sys.argv[2], "w").write(s[:i + 1] + 'echo "$ASTRAL_REQUEST_LOG"\n')
PY
RL=$(bash "$R/rl.sh" 2>/dev/null | tail -1); rm -f "$R/rl.sh"
[ -n "$RL" ] && [ -f "$RL" ] || { log "production request log not found"; exit 1; }
NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc"
nice -n 19 "$NVCC" -O3 -std=c++17 -lineinfo -gencode arch=compute_89,code=sm_89 -DUNPACKED -I "$LAB/src/q4m0/crates/kernels-src/cu" -o "$O/bench_unp" "$O/q4_v3_488_bench_ex.cu" > "$R/nvcc_unp.log" 2>&1
log "nvcc unp rc=$?"
gpu_step() {   # name, command...
  local name=$1; shift; local idle=0
  for _ in $(seq 40); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 15; done
  [ "$idle" -ge 120 ] || { log "$name skipped: request log busy (idle $idle s)"; return; }
  local free; free=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits | head -1)
  local m0; m0=$(stat -c %Y "$RL")
  timeout 1800 nice -n 5 "$@" > "$R/$name.txt" 2>&1; local rc=$?
  local m1; m1=$(stat -c %Y "$RL")
  log "$name rc=$rc free_before=${free}MiB request_during=$([ "$m0" = "$m1" ] && echo no || echo YES) lines=$(wc -l < "$R/$name.txt")"
  g "$name"
}
gpu_step bench_unp "$O/bench_unp"
g after_1b
