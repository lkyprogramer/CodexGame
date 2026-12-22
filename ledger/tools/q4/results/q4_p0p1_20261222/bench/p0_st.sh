#!/usr/bin/env bash
# Builds the CLI in src/q4m0 and runs chosen selftest groups beside production (idle rule, driver guard before and after).
# usage (from $LAB): bash scratch/p0/p0_st.sh <run name> <groups> [VAR=value ...]
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
R="$LAB/runs/q4/$1"; G=$2; shift 2; mkdir -p "$R"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$R/STATUS"; }
g() { bash pkg/tools/driver_guard.sh check evidence/driver-baseline.txt > "$R/guard_$1.txt" 2>&1; local rc=$?; [ $rc -ne 3 ] || { log "guard rc=3 at $1"; exit 3; }; log "guard_$1 rc=$rc"; }
g before
export CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8"
B=$(cd src/q4m0 && PATH="$CUDA_PATH/bin:$PATH" nice -n 19 cargo build --release -j 2 -p astral-cli > "$R/build.log" 2>&1; echo $?)
log "commit $(git -C src/q4m0 rev-parse HEAD) build rc=$B"
[ "$B" = 0 ] || { grep -E -A 12 '^error' "$R/build.log" | head -60; exit 1; }
P="$HOME/qwen4-prod"
python3 -IB - "$P/run.sh" "$R/rl.sh" <<'PY'
import sys
s = open(sys.argv[1]).read()
i = s.index('\nexec ')
open(sys.argv[2], "w").write(s[:i + 1] + 'echo "$ASTRAL_REQUEST_LOG"\n')
PY
RL=$(bash "$R/rl.sh" 2>/dev/null | tail -1); rm -f "$R/rl.sh"
[ -n "$RL" ] && [ -f "$RL" ] || { log "production request log not found"; exit 1; }
idle=0
for _ in $(seq 240); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 15; done
[ "$idle" -ge 120 ] || { log "skipped: request log busy (idle $idle s)"; exit 1; }
free=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits | head -1); m0=$(stat -c %Y "$RL")
: > "$R/selftest.txt"
for one in $(echo "$G" | tr ',' ' '); do
  env "$@" ASTRAL_SELFTEST_ONLY="$one" timeout 600 nice -n 5 "$CARGO_TARGET_DIR/release/astral" selftest > "$R/st_$one.txt" 2>&1; rc=$?
  log "group $one rc=$rc pass=$(grep -c '^PASS' "$R/st_$one.txt") fail=$(grep -c '^FAIL' "$R/st_$one.txt") $(grep -m1 '^error' "$R/st_$one.txt")"
  cat "$R/st_$one.txt" >> "$R/selftest.txt"
done
if [ -n "${BENCH:-}" ]; then
  "$NVCC" -O3 -std=c++17 -gencode arch=compute_89,code=sm_89 -o "$R/bench" "$LAB/scratch/p0/$BENCH.cu" -lcuda > "$R/nvcc.log" 2>&1; log "nvcc rc=$?"; head -20 "$R/nvcc.log"
  timeout 900 "$R/bench" ${BENCH_ARGS:-} > "$R/$BENCH.txt" 2>&1; log "$BENCH rc=$?"; cat "$R/$BENCH.txt"
fi
log "free_before=${free}MiB request_during=$([ "$m0" = "$(stat -c %Y "$RL")" ] && echo no || echo YES)"
g after
grep -A1 '^FAIL' "$R/selftest.txt" | head -40; grep -A1 plain_rows "$R/selftest.txt"
