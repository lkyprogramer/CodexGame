#!/usr/bin/env bash
# v3.0.487 V2 stage 1 (user go 2026-12-21): precheck, release build, selftest and the two microbenchmarks of fork 6ad7388
# (ASTRAL_Q4_HC_PIPE, default off). Production keeps running: every GPU step waits for its request log to be idle >= 120 s and
# records whether a request arrived during the step; the driver guard runs before and after.
# usage (from $LAB): (setsid bash scratch/v2/v2_stage1.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
O="$LAB/scratch/v2"; C=6ad738840b5b67c0350d50a1a8a575c3d37b712e; echo $$ > "$O/pid"
R="$LAB/runs/q4/v2s1"; [ -e "$R" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$R"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$R/STATUS"; }
g() { guard > "$R/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
trap 'log STAGE1_DONE' EXIT
g before
P="$HOME/qwen4-prod"
python3 -IB - "$P/run.sh" "$R/rl.sh" <<'PY'
import sys
s = open(sys.argv[1]).read()
i = s.index('\nexec ')
open(sys.argv[2], "w").write(s[:i + 1] + 'echo "$ASTRAL_REQUEST_LOG"\n')
PY
RL=$(bash "$R/rl.sh" 2>/dev/null | tail -1); rm -f "$R/rl.sh"
[ -n "$RL" ] && [ -f "$RL" ] || { log "production request log not found"; exit 1; }
bash "$LAB/scratch/q4_precheck.sh" "$O/v2.bundle" "$C" "$R" > "$R/precheck.out" 2>&1; rc=$?
log "precheck rc=$rc $(tr '\n' ' ' < "$R/precheck.txt" 2>/dev/null)"
grep -q "^fmt=0" "$R/precheck.txt" && grep -q "^clippy=0" "$R/precheck.txt" || { log "precheck failed: stop"; exit 1; }
export CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
cd "$LAB/src/q4m0" || exit 1
[ "$(git rev-parse HEAD)" = "$C" ] || { log "checkout mismatch"; exit 1; }
nice -n 19 cargo build --release -j 2 -p astral-cli > "$R/build.log" 2>&1; rc=$?
BIN="$LAB/runs/q4/bin/astral-q4-${C:0:8}"
[ $rc = 0 ] && cp -p "$CARGO_TARGET_DIR/release/astral" "$BIN" || { log "build rc=$rc: stop"; exit 1; }
log "build ok $(sha256sum "$BIN" | cut -d' ' -f1)"
for b in dz mix; do
  nice -n 19 "$NVCC" -O3 -std=c++17 -lineinfo -gencode arch=compute_89,code=sm_89 -I "$LAB/src/q4m0/crates/kernels-src/cu" -o "$O/bench_$b" "$O/q4_v2_487_bench_$b.cu" > "$R/nvcc_$b.log" 2>&1
  log "nvcc $b rc=$?"
done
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
gpu_step selftest "$BIN" selftest
gpu_step bench_dz "$O/bench_dz"
gpu_step bench_mix "$O/bench_mix"
g after
