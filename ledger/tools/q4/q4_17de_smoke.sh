#!/usr/bin/env bash
# Q4-17d / Q4-17e smoke for M2b (exploration only, no verdict; v3.0.238). Arms, all ASTRAL_P1_PREFILL=all
# ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 (M2a's k):
#   k    as M2a                ka   k + ASTRAL_Q4_ARENA=1 (weight arena)     kad  ka + ASTRAL_Q4_DRAFT=q8 (Q8_0 DFlash2)
# F = fork $2 (Q4-17d draft Q8_0, Q4-17e weight arena, selftest bump case). Waits (up to 6 h) until neither queue
# 2026-12-07e (M2a) nor 2026-12-07f (XB-01) runs, then in non-timed phases: q4_precheck.sh (fmt, clippy), the release
# build of F from scratch/q4r_17de.bundle and the qwen4 model unit tests; then one GPU job at a time, guard before and
# after each, nvidia-smi memory every 100 ms, CUDA_MODULE_LOADING=EAGER, other ASTRAL_ switches unset:
#   K  selftest (adds the bump scope case)
#   S  a1 a2 a3 l (queue 2026-12-07a's ids): qwen4-spec (DFlash2) --n 192; k, ka, kad
#      (ka must equal k token for token and round for round: the arena moves addresses only)
#   P  e3_12k: qwen4-spec (DFlash2) --n 32; k, ka, kad
#   W  plain only (draft none) on T17's 204,800 Qwen4 ids (longdoc_t17), capacity 206,848, --n 64; k, ka (the arena's
#      saving at the same input)
#   L  with DFlash2, T17's ids, --n 256: kad at 131,072 (capacity 133,120) and 204,800 (capacity 206,848); ka at
#      204,800 (does it fit with the BF16 draft?)
# usage (from $LAB): (setsid bash scratch/q4_17de_smoke.sh <package commit> <F commit, full> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/q417de_smoke"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; Q7A="$LAB/runs/queue_20261207a"; LP="$LAB/runs/q4/long_prompts"; LD="$LAB/runs/q4/longdoc_t17"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
cd "$LAB" || exit 1
log "package $PC; F $FC; waiting for queues 2026-12-07e and 2026-12-07f"
for _ in $(seq 1 720); do pgrep -f "scratch/(q4_17_m2a_queue|xb01_queue)\.sh" > /dev/null || break; sleep 30; done
pgrep -f "scratch/(q4_17_m2a_queue|xb01_queue)\.sh" > /dev/null && { log "queues still running"; exit 1; }
log "queues ended: e $(tail -1 "$LAB/runs/queue_20261207e/STATUS" | cut -c1-80); f $(tail -1 "$LAB/runs/queue_20261207f/STATUS" | cut -c1-80)"
bash scratch/q4_precheck.sh "$LAB/scratch/q4r_17de.bundle" "$FC" "$Q/precheck" > "$Q/precheck.out" 2>&1
log "precheck rc=$?: $(grep -E '^(fmt|clippy|diag)' "$Q/precheck/precheck.txt" 2>/dev/null | tr '\n' ' ')"
bash scratch/safe_io.sh || { log "timing phase: not building"; exit 1; }
(
  export CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" \
         CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
  cd src/q4m0 && [ "$(git rev-parse HEAD)" = "$FC" ] && nice -n 19 cargo build --release -j 2 -p astral-cli > "$Q/build.log" 2>&1 \
    && cp -p "$CARGO_TARGET_DIR/release/astral" "$F"
) || { log "build failed (build.log)"; exit 1; }
log "built $(sha256sum "$F" | cut -c1-16)"
(
  export CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" \
         CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
  cd src/q4m0 && nice -n 19 cargo test --release -j 2 -p astral-model --lib qwen4:: > "$Q/test_model.log" 2>&1
); log "T qwen4 model tests rc=$?: $(grep -E '^test result' "$Q/test_model.log" | tail -1)"
for p in a1 a2 a3 l; do cp "$Q7A/$p.ids" "$Q/$p.ids" || { log "ids copy failed"; exit 1; }; done
cp "$LP/e3_12k.ids" "$Q/e3_12k.ids" || { log "copy failed"; exit 1; }
for n in 131072 204800; do
  [ "$(wc -w < "$LD/doc_$n.ids")" -eq "$n" ] || { log "doc_$n.ids has the wrong length"; exit 1; }
done
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX ASTRAL_Q4_PROFILE ASTRAL_Q4_DENSE_KEEP ASTRAL_Q4_ARENA ASTRAL_Q4_DRAFT
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
K="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8"
run() {  # tag, file stem, arm (k | ka | kad | -), astral words...
  local tag=$1 stem=$2 arm=$3 used S c e; shift 3
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return; }
  case $arm in k) e="$K" ;; ka) e="$K ASTRAL_Q4_ARENA=1" ;; kad) e="$K ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8" ;; *) e="" ;; esac
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  env $e timeout 3600 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(tail -1 "$Q/$stem.log" | cut -c1-200)"
  g "$stem"
}
g before
run "K selftest" K_selftest - selftest
for p in a1 a2 a3 l; do for a in k ka kad; do run "S $p $a" "S_${p}_$a" "$a" qwen4-spec "$M" "$D" "$Q/S_${p}_$a" --n 192 @"$Q/$p.ids"; done; done
for a in k ka kad; do run "P e3_12k $a" "P_e3_12k_$a" "$a" qwen4-spec "$M" "$D" "$Q/P_e3_12k_$a" --n 32 @"$Q/e3_12k.ids"; done
for a in k ka; do run "W 204800 $a" "W_204800_$a" "$a" qwen4-spec "$M" none "$Q/W_204800_$a" --n 64 --capacity 206848 @"$LD/doc_204800.ids"; done
run "L 131072 kad" L_131072_kad kad qwen4-spec "$M" "$D" "$Q/L_131072_kad" --n 256 --capacity 133120 @"$LD/doc_131072.ids"
run "L 204800 kad" L_204800_kad kad qwen4-spec "$M" "$D" "$Q/L_204800_kad" --n 256 --capacity 206848 @"$LD/doc_204800.ids"
run "L 204800 ka" L_204800_ka ka qwen4-spec "$M" "$D" "$Q/L_204800_ka" --n 256 --capacity 206848 @"$LD/doc_204800.ids"
g after
log "SMOKE_DONE"
