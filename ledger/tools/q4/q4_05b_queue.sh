#!/usr/bin/env bash
# Queue 2026-12-05b: Q4-10a (contract: docs/07_tasks.md, Q4-10 row, v3.0.188; scheduling v3.0.189). Starts once
# Q4-09b (inside queue 2026-12-05a) has finished its GPU dumps, so the GPU is used while Q4-09b's CPU reference runs:
#   - a Q4-09 run and a Q4-09b run newer than this queue must exist; Q4-09's verdict must not be FAIL and Q4-09b's
#     main dump must have rc=0; if queue 2026-12-05a ends first, its RESULT line decides the same way;
#   - then, with no queue other than 2026-12-05a running, builds fork commit $2 (q4-m0: qwen4-gpu --tmax) in src/q4m0
#     under nice from scratch/q4r.bundle, runs the qwen4 unit tests, and runs q4_10a_run.sh with that binary.
# Reading the Q4-10a verdict needs Q4-09b PASS as well (07); this queue only records both. Tools come from the lab
# package at commit $1, unpacked to $LAB/pkg_<commit>. QUEUE_DONE only says the queue ended; the outcome is the RESULT line.
# usage (from $LAB): setsid bash scratch/queue_20261205b.sh <package commit> <fork commit, full hash>
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261205b"; [ -e "$Q" ] && { echo "queue dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
skip() { log "$1; Q4-10a not run"; log "RESULT not run"; log QUEUE_DONE; exit 0; }
PC=${1:?package commit}; FC=${2:?fork commit}
P="$LAB/pkg_$PC"; A="$LAB/runs/queue_20261205a/STATUS"
[ -f "$P/tools/q4/q4_10a_run.sh" ] && [ -f "$LAB/scratch/q4r.bundle" ] || { log "package or bundle missing"; log "RESULT not run"; exit 1; }
log "waiting for the Q4-09b GPU dumps (package $PC, fork $FC)"
while :; do
  R9=$(cat "$LAB/runs/q4/LATEST_Q409" 2>/dev/null); R9B=$(cat "$LAB/runs/q4/LATEST_Q409B" 2>/dev/null)
  if [ -n "$R9B" ] && [ "$R9B" -nt "$Q" ] && grep -q -E "gpu_old (rc=|failed)" "$R9B/STATUS" 2>/dev/null; then break; fi
  if grep -q QUEUE_DONE "$A" 2>/dev/null; then
    RL=$(grep RESULT "$A" | tail -1)
    case "$RL" in *"Q4-09 verdict FAIL"*) skip "queue 2026-12-05a: $RL" ;; *"Q4-09b verdict PASS"*) break ;; *) skip "queue 2026-12-05a: $RL" ;; esac
  fi
  pgrep -f '^bash scratch/queue_20261205a[.]sh' > /dev/null || grep -q QUEUE_DONE "$A" 2>/dev/null || { sleep 5; grep -q QUEUE_DONE "$A" 2>/dev/null || { log "queue 2026-12-05a ended without QUEUE_DONE"; log "RESULT not run"; exit 1; }; }
  sleep 60
done
[ -n "$R9" ] && [ "$R9" -nt "$Q" ] || skip "no Q4-09 run newer than this queue"
V9=$(tail -1 "$R9/cmp.out" 2>/dev/null)
case "$V9" in "verdict PASS"|"verdict BLOCKED") ;; *) skip "Q4-09: ${V9:-no verdict}" ;; esac
grep -q "gpu rc=0" "$R9B/STATUS" || skip "Q4-09b main dump failed: $(grep -m1 '^[^ ]* gpu rc=' "$R9B/STATUS")"
log "Q4-09 $V9; Q4-09b GPU dumps done ($R9B)"
while pgrep -f '^bash scratch/queue_2026120(4[a-z]|5[c-z])[.]sh' > /dev/null; do sleep 60; done  # any queue but 2026-12-05a and this one
cd "$LAB" || exit 1
git -C src/astral fetch -q "$LAB/scratch/q4r.bundle" +q4-m0:refs/heads/q4-m0 \
  && git -C src/q4m0 reset -q --hard && git -C src/q4m0 clean -fdq crates && git -C src/q4m0 checkout -q --detach "$FC" \
  && [ "$(git -C src/q4m0 rev-parse HEAD)" = "$FC" ] || { log "checkout of $FC failed"; log "RESULT not run"; exit 1; }
export CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
(cd src/q4m0 && nice -n 19 cargo build --release -j 2 -p astral-cli) > "$Q/build.log" 2>&1 || { log "build failed: $(grep -m1 -E '^error' "$Q/build.log")"; log "RESULT not run"; exit 1; }
(cd src/q4m0 && cargo fmt -p astral-cli -- --check) > "$Q/fmt.log" 2>&1; log "fmt rc=$?"
(cd src/q4m0 && nice -n 19 cargo test --release -j 2 -p astral-model --lib qwen4::) > "$Q/test.log" 2>&1 || { log "qwen4 unit tests failed"; log "RESULT not run"; exit 1; }
log "tests: $(grep -m1 'test result' "$Q/test.log")"
B="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
cp -p "$CARGO_TARGET_DIR/release/astral" "$B" || exit 1
log "built $FC: $(sha256sum "$B" | cut -c1-64)"
bash "$P/tools/q4/q4_10a_run.sh" "$B" > "$Q/q410a.log" 2>&1; c=$?
R=$(cat "$LAB/runs/q4/LATEST_Q410A" 2>/dev/null); log "Q4-10a rc=$c $(tail -1 "$R/STATUS" 2>/dev/null)"
[ $c = 3 ] && { log "guard rc=3: stopped"; exit 3; }
log "RESULT Q4-10a $(tail -1 "$R/cmp.out" 2>/dev/null || echo none)"
log QUEUE_DONE
