#!/usr/bin/env bash
# Compiles microbenchmarks (nice) and runs each beside production when its request log has been idle for 120 s.
# usage (from $LAB): bash scratch/p0/p0_bench.sh <run name> <bench> ...
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
R="$LAB/runs/q4/$1"; shift; mkdir -p "$R"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$R/STATUS"; }
g() { bash pkg/tools/driver_guard.sh check evidence/driver-baseline.txt > "$R/guard_$1.txt" 2>&1; local rc=$?; [ $rc -ne 3 ] || { log "guard rc=3 at $1"; exit 3; }; log "guard_$1 rc=$rc"; }
g before
NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc"
python3 -IB - "$HOME/qwen4-prod/run.sh" "$R/rl.sh" <<'PY'
import sys
s = open(sys.argv[1]).read()
i = s.index('\nexec ')
open(sys.argv[2], "w").write(s[:i + 1] + 'echo "$ASTRAL_REQUEST_LOG"\n')
PY
RL=$(bash "$R/rl.sh" 2>/dev/null | tail -1); rm -f "$R/rl.sh"
[ -n "$RL" ] && [ -f "$RL" ] || { log "production request log not found"; exit 1; }
for b in "$@"; do
  nice -n 19 "$NVCC" -O3 -std=c++17 --expt-relaxed-constexpr -gencode arch=compute_89,code=sm_89 -I src/q4m0/crates/kernels-src/cu -o "$R/$b" "scratch/p0/$b.cu" > "$R/$b.nvcc" 2>&1; rc=$?; log "nvcc $b rc=$rc"
  [ $rc = 0 ] || { grep -E 'error' "$R/$b.nvcc" | head; continue; }
  idle=0
  for _ in $(seq 100); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 15; done
  [ "$idle" -ge 120 ] || { log "$b skipped: production busy"; continue; }
  m0=$(stat -c %Y "$RL"); timeout 900 "$R/$b" > "$R/$b.txt" 2>&1; rc=$?
  log "$b rc=$rc request_during=$([ "$m0" = "$(stat -c %Y "$RL")" ] && echo no || echo YES)"; cat "$R/$b.txt"; rm -f "$R/$b"
done
g after
