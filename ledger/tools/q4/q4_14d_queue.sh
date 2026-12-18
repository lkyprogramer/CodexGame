#!/usr/bin/env bash
# Queue 2026-12-06r (v3.0.228): Q4-14d P1 prefill on tensor cores (contract: docs/07_tasks.md, Q4 row, Q4-14d). F = fork
# $2 (gemv.cu astral_gemm_bf16_tf32 / _s and astral_moe_mma_items, ASTRAL_P1_PREFILL, off by default; GPU greedy,
# Q4-14b's grouping and Q4-14c's sorting on). Arms: p0 (ASTRAL_P1_PREFILL unset) and p1 (ASTRAL_P1_PREFILL=all). One GPU
# job at a time: the GPU must be idle before each run, guard runs before and after each; nvidia-smi samples memory every
# 100 ms; CUDA_MODULE_LOADING=EAGER; ASTRAL_SHARED_ROWS, ASTRAL_STATE_COMMIT, ASTRAL_GPU_GREEDY, ASTRAL_MOE_GROUP,
# ASTRAL_MOE_SORT and ASTRAL_P1_PREFILL unset unless a run sets one.
#   K  F selftest
#   X  F qwen4-txn --state-commit --tail 64 on s (Q4-08 p2) and l (the Q4-09b prompt), arms txn,gdn,ple,replay,overrun,hist
#   R  F qwen4-gpu on Q4-08's p1..p3 (--teacher, --generate 32)
#   M  F qwen4-spec mtp --n 192 --depth 1,2,3,4,5 --hnorm global on a1 a2 a3 l
#   S  timed, 3 rounds: per prompt F qwen4-spec (DFlash2) --n 192, p0 and p1 back to back, p0 first in odd rounds
#   P  timed, 3 rounds: e3_8k and e3_12k (runs/q4/long_prompts, sha256 checked below), qwen4-spec (DFlash2) --n 32, p0 and
#      p1 back to back, p0 first in odd rounds
#   E  F xm-score on Q4-09's kept E1 jobs (283 items), p0 then p1; ASTRAL_Q4_PROFILE=P0 and the XM identity (engine
#      commit, binary, asset manifest and tokenizer sha256) exported for this stage only
# The verdict is q4_14d_check.py's alone (scratch/ copy, q4_14c_check.py, q4_14b_check.py, q4_14a_check.py and
# lq_pw04_check.py beside it). The f32 go only after it says PASS and q14d.json is on disk (their sha256 are in it).
# usage (from $LAB): setsid bash scratch/queue_20261206r.sh <package commit> <F commit, full>
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261206r"; [ -e "$Q" ] && { echo "queue dir exists" >&2; exit 1; }; mkdir -p "$Q/X"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
R8="$LAB/runs/q4/gpu_20261205T071812Z"; RD="$LAB/runs/q4/refd_20261204T222613Z"; Q13="$LAB/runs/queue_20261206h"
Q13M="$LAB/runs/queue_20261206n"; PW05="$LAB/runs/queue_20261206m/pw05.json"; Q9B="$LAB/runs/q4/q409b_20261205T061526Z"
Q409="$LAB/runs/q4/q409_20261205T072032Z"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
PY="$LAB/venv-convert/bin/python"; CK="$LAB/scratch/q4_14d_check.py"; LP="$LAB/runs/q4/long_prompts"
for x in "$F" "$PY"; do [ -x "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }; done
for x in "$CK" "$LAB/scratch/q4_14c_check.py" "$LAB/scratch/q4_14b_check.py" "$LAB/scratch/q4_14a_check.py" "$LP/e3_8k.ids" "$LP/e3_12k.ids" \
         "$LAB/scratch/lq_pw04_check.py" "$R8/p1.logits.f32" "$RD/p2.ids" "$Q9B/ids.txt" "$PW05" "$Q13/S_a1.json" "$Q13/S_l.json" \
         "$Q13M/C_a1.json" "$Q13M/C_l.json" "$D/config.json" "$Q409/e1.jsonl" "$Q409/e1.kept.jobs.jsonl" "$M/tokenizer-compat/tokenizer.json"; do
  [ -s "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }
done
free=$(df -BG --output=avail "$Q" | tail -1 | tr -dc 0-9)
[ "$free" -ge 20 ] || { log "only $free GiB free"; log "RESULT not run"; exit 1; }
for p in a1 a2 a3 l; do cp "$Q13/$p.ids" "$Q/$p.ids" || { log "ids copy failed"; log "RESULT not run"; exit 1; }; done
for p in e3_8k e3_12k; do cp "$LP/$p.ids" "$Q/$p.ids" || { log "ids copy failed"; log "RESULT not run"; exit 1; }; done
sha_ok() { [ "$(sha256sum "$1" | cut -d" " -f1)" = "$2" ]; }
sha_ok "$Q/e3_8k.ids" 45e6ef8676d2b80720196caacf3a94d62770e04cc5c97fbf321723d60c73299b \
  && sha_ok "$Q/e3_12k.ids" 1c4892990f11dabad583c8b7904639cc304b4b8f27ee8f22a038c80bab5b8c53 \
  && sha_ok "$Q409/assets.sha256" b3251d9a02dbf8b02fafffc9debc92ee461a46841d4d5330f7834834cdd9aedf \
  && sha_ok "$M/tokenizer-compat/tokenizer.json" acfb8b5f1aefe5b6705cb33f4bd82e0525efcd6c26658f26a15397696983262e \
  || { log "prompt, asset or tokenizer sha256 mismatch"; log "RESULT not run"; exit 1; }
cp "$RD/p2.ids" "$Q/X/s.ids" && cp "$Q9B/ids.txt" "$Q/X/l.ids" && cp "$Q409/e1.kept.jobs.jsonl" "$Q/e1.jobs.jsonl" \
  || { log "input copy failed"; log "RESULT not run"; exit 1; }
log "package $PC; F $FC $(sha256sum "$F" | cut -c1-16); checker $(sha256sum "$CK" | cut -c1-16)"
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_Q4_PROFILE ASTRAL_Q4_TMAX
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
rcs=0; TO=3600
run() {  # tag, file stem (no /), binary, env assignment (- for none), astral words...
  local tag=$1 stem=$2 bin=$3 ev=$4 used S c; shift 4
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; rcs=1; return; }
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  if [ "$ev" = - ]; then
    timeout $TO "$bin" "$@" > "$Q/$stem.log" 2>&1; c=$?
  else
    env "$ev" timeout $TO "$bin" "$@" > "$Q/$stem.log" 2>&1; c=$?
  fi
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(tail -1 "$Q/$stem.log")"; [ $c = 0 ] || rcs=1
  g "$stem"
}
arm_env() { if [ "$1" = p0 ]; then echo -; else echo ASTRAL_P1_PREFILL=all; fi; }
cd "$LAB" || exit 1
g before
run "K selftest" K_selftest "$F" - selftest
for p in s l; do
  run "X $p" "X_$p" "$F" - qwen4-txn "$M" "$Q/X/$p" --tail 64 --state-commit --arms txn,gdn,ple,replay,overrun,hist @"$Q/X/$p.ids"
done
for p in p1 p2 p3; do run "R $p" "R_$p" "$F" - qwen4-gpu "$M" "$Q/R_$p" --teacher "$RD/$p" --generate 32 @"$RD/$p.ids"; done
for p in a1 a2 a3 l; do run "M $p" "M_$p" "$F" - qwen4-spec "$M" mtp "$Q/M_$p" --n 192 --depth 1,2,3,4,5 --hnorm global @"$Q/$p.ids"; done
for k in 1 2 3; do
  if [ $((k % 2)) = 1 ]; then order="p0 p1"; else order="p1 p0"; fi
  for p in a1 a2 a3 l; do
    for a in $order; do
      run "S $p $a r$k" "S_${p}_${a}_r$k" "$F" "$(arm_env $a)" qwen4-spec "$M" "$D" "$Q/S_${p}_${a}_r$k" --n 192 @"$Q/$p.ids"
    done
  done
  for p in e3_8k e3_12k; do
    for a in $order; do
      run "P $p $a r$k" "P_${p}_${a}_r$k" "$F" "$(arm_env $a)" qwen4-spec "$M" "$D" "$Q/P_${p}_${a}_r$k" --n 32 @"$Q/$p.ids"
    done
  done
done
export ASTRAL_Q4_PROFILE=P0 XM_ENGINE=astral XM_MODEL=qwen4-35b-a3b/radixark-nvfp4 XM_PROFILE=qwen4/astral/P0 XM_MODEL_ID=qwen4-35b-a3b/radixark-nvfp4 \
  XM_ENGINE_COMMIT="$FC" XM_BINARY_SHA256="$(sha256sum "$F" | cut -d" " -f1)" \
  XM_ASSET_SHA256=b3251d9a02dbf8b02fafffc9debc92ee461a46841d4d5330f7834834cdd9aedf \
  XM_TOKENIZER_SHA256=acfb8b5f1aefe5b6705cb33f4bd82e0525efcd6c26658f26a15397696983262e
TO=7200
for a in p0 p1; do run "E $a" "E_$a" "$F" "$(arm_env $a)" xm-score "$M" "$Q/e1.jobs.jsonl" "$Q/E_$a.jsonl"; done
# The verdict is the strict check's alone; the f32 go only after it says PASS and its receipt is on disk.
nice -n 10 "$PY" -I "$CK" "$Q" --q13 "$Q13" --q13m "$Q13M" --r8 "$R8" --pw05 "$PW05" --q409 "$Q409" --rcs "$rcs" --out "$Q/q14d.json" > "$Q/q14d.out" 2>&1; cc=$?
V=$(tail -1 "$Q/q14d.out"); case "$V" in PASS|NO_BENEFIT|FAIL) ;; *) V=FAIL ;; esac
sync
log "Q4-14d strict check rc=$cc: $V"
if [ "$V" = PASS ] && [ "$cc" = 0 ] && [ -s "$Q/q14d.json" ]; then
  rm -f "$Q"/R_p?.*.f32 "$Q"/X/*.f32
  log "f32 deleted (sha256 in q14d.json)"
else
  log "all files kept (strict check $V)"
fi
g after
log "RESULT Q4-14d P1 prefill verdict $V"
log "QUEUE_DONE"
