#!/usr/bin/env bash
# Queue 2026-12-05b2: compile check of the Q4-11 draft CPU reference (fork q4-m0, qwen4/draft_ref.rs) in a non-timing
# window, CPU only. Waits until queue 2026-12-05b has ended (it builds the same tree for Q4-10a) and no queue but
# 2026-12-05a runs, then checks out fork commit $1 in src/q4m0 from scratch/q4r.bundle and runs cargo fmt --check and
# the qwen4 unit tests under nice. The outcome is the RESULT line; QUEUE_DONE only says the queue ended.
# usage (from $LAB): setsid bash scratch/queue_20261205b2.sh <fork commit, full hash>
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261205b2"; [ -e "$Q" ] && { echo "queue dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
FC=${1:?fork commit}
log "waiting for queue 2026-12-05b (fork $FC)"
while pgrep -f '^bash scratch/queue_20261205b[.]sh' > /dev/null; do sleep 60; done
while pgrep -f '^bash scratch/queue_2026120(4[a-z]|5[c-z])[.]sh' > /dev/null; do sleep 60; done  # any queue but 2026-12-05a
cd "$LAB" || exit 1
git -C src/astral fetch -q "$LAB/scratch/q4r.bundle" +q4-m0:refs/heads/q4-m0 \
  && git -C src/q4m0 reset -q --hard && git -C src/q4m0 clean -fdq crates && git -C src/q4m0 checkout -q --detach "$FC" \
  && [ "$(git -C src/q4m0 rev-parse HEAD)" = "$FC" ] || { log "checkout of $FC failed"; log "RESULT not run"; log QUEUE_DONE; exit 1; }
export CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
(cd src/q4m0 && cargo fmt -p astral-model -- --check) > "$Q/fmt.log" 2>&1; log "fmt rc=$?"
(cd src/q4m0 && nice -n 19 cargo test --release -j 2 -p astral-model --lib qwen4::) > "$Q/test.log" 2>&1; c=$?
log "failures: $(grep -E '^test .* FAILED$|^error(\[E[0-9]+\])?:' "$Q/test.log" | head -5 | tr '\n' ';')"
log "RESULT draft_ref rc=$c $(grep -m1 'test result' "$Q/test.log")"
log QUEUE_DONE
