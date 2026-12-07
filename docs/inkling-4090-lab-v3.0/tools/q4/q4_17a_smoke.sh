#!/usr/bin/env bash
# Q4-17a D0 smoke (exploration only, no verdict; v3.0.232): the dense trunk in Q8_0 (ASTRAL_Q4_DENSE=q8, arm q) against
# the matrices as released (unset, arm b), both with ASTRAL_P1_PREFILL=all. The numbers set the Q4-17a contract's
# thresholds; nothing here changes a default. Waits (up to 4 h) for queue 2026-12-07c's RESULT line, then builds fork $2
# from scratch/q4r_17a.bundle in src/q4m0 (nice, release only, non-timed), then one GPU job at a time, guard before
# and after each, nvidia-smi memory every 100 ms; CUDA_MODULE_LOADING=EAGER, other ASTRAL_ switches unset:
#   K  F selftest (adds the astral_gemm_q8_0_tf32 cases)
#   S  a1 a2 a3 l (queue 2026-12-07a's ids): qwen4-spec (DFlash2) --n 192, b then q
#   P  e3_12k: qwen4-spec (DFlash2) --n 32, b then q
#   E  xm-score on the first 40 of Q4-09's kept E1 jobs, b then q
# usage (from $LAB): (setsid bash scratch/q4_17a_smoke.sh <package commit> <F commit, full> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/q417a_smoke"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; Q7A="$LAB/runs/queue_20261207a"; Q7B="$LAB/runs/queue_20261207c"
Q409="$LAB/runs/q4/q409_20261205T072032Z"; LP="$LAB/runs/q4/long_prompts"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
cd "$LAB" || exit 1
log "package $PC; F $FC; waiting for queue 2026-12-07c"
for _ in $(seq 1 480); do grep -q "^.* RESULT " "$Q7B/STATUS" 2>/dev/null && break; sleep 30; done
grep -q "^.* RESULT " "$Q7B/STATUS" 2>/dev/null || { log "queue 2026-12-07c has no RESULT"; exit 1; }
sleep 60
bash scratch/safe_io.sh || { log "timing phase: not building"; exit 1; }
git -C src/astral fetch -q "$LAB/scratch/q4r_17a.bundle" +q4-m0:refs/heads/q4-m0 || { log "fetch failed"; exit 1; }
git -C src/q4m0 reset -q --hard && git -C src/q4m0 clean -fdq crates && git -C src/q4m0 checkout -q --detach "$FC" || { log "checkout failed"; exit 1; }
(
  export CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" \
         CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
  cd src/q4m0 && nice -n 19 cargo build --release -j 2 -p astral-cli > "$Q/build.log" 2>&1 \
    && cp -p "$CARGO_TARGET_DIR/release/astral" "$F"
) || { log "build failed (build.log)"; exit 1; }
log "built $(sha256sum "$F" | cut -c1-16)"
for p in a1 a2 a3 l; do cp "$Q7A/$p.ids" "$Q/$p.ids" || { log "ids copy failed"; exit 1; }; done
cp "$LP/e3_12k.ids" "$Q/e3_12k.ids" && head -40 "$Q409/e1.kept.jobs.jsonl" > "$Q/e1_40.jsonl" || { log "copy failed"; exit 1; }
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
run() {  # tag, file stem, arm (b | q | -), astral words...
  local tag=$1 stem=$2 arm=$3 used S c; shift 3
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return; }
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  case $arm in
    b) env ASTRAL_P1_PREFILL=all timeout 3600 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$? ;;
    q) env ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 timeout 3600 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$? ;;
    *) timeout 3600 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$? ;;
  esac
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(tail -1 "$Q/$stem.log")"
  g "$stem"
}
g before
run "K selftest" K_selftest - selftest
for p in a1 a2 a3 l; do for a in b q; do run "S $p $a" "S_${p}_$a" "$a" qwen4-spec "$M" "$D" "$Q/S_${p}_$a" --n 192 @"$Q/$p.ids"; done; done
for a in b q; do run "P e3_12k $a" "P_e3_12k_$a" "$a" qwen4-spec "$M" "$D" "$Q/P_e3_12k_$a" --n 32 @"$Q/e3_12k.ids"; done
for a in b q; do run "E $a" "E_$a" "$a" xm-score "$M" "$Q/e1_40.jsonl" "$Q/E_$a.jsonl"; done
log "SMOKE_DONE"
