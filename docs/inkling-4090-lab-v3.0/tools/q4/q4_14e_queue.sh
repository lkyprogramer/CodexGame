#!/usr/bin/env bash
# Queue 2026-12-07a (v3.0.229): Q4-14e the gated-residual mix in token tiles (contract: docs/07_tasks.md, Q4 row, Q4-14e).
# F = fork $2 (qwen4.cu astral_q4_hc_mix_tiled, ASTRAL_HC_TILE, on by default; GPU greedy, Q4-14b's grouping and Q4-14c's
# sorting on; P1 prefill off by default). Arms: off (ASTRAL_HC_TILE=0) and on (unset). One GPU job at a time: the GPU must
# be idle before each run, guard runs before and after each; nvidia-smi samples memory every 100 ms;
# CUDA_MODULE_LOADING=EAGER; ASTRAL_SHARED_ROWS, ASTRAL_STATE_COMMIT, ASTRAL_GPU_GREEDY, ASTRAL_MOE_GROUP, ASTRAL_MOE_SORT,
# ASTRAL_P1_PREFILL and ASTRAL_HC_TILE unset unless a run sets one.
#   K  F selftest
#   X  F qwen4-txn --state-commit --tail 64 on s (Q4-08 p2) and l (the Q4-09b prompt), arms txn,gdn,ple,replay,overrun,hist
#   R  F qwen4-gpu on Q4-08's p1..p3 (--teacher, --generate 32)
#   M  F qwen4-spec mtp --n 192 --depth 1,2,3,4,5 --hnorm global on a1 a2 a3 l
#   S  timed, 5 rounds: per prompt F qwen4-spec (DFlash2) --n 192, off and on back to back, off first in odd rounds
#   P  timed, 3 rounds: e3_8k and e3_12k (runs/q4/long_prompts, sha256 checked below), qwen4-spec (DFlash2) --n 32, off
#      and on back to back, off first in odd rounds
#   Q  timed, 3 rounds: l and e3_12k with ASTRAL_P1_PREFILL=all, --n 32, off and on back to back
# The verdict is q4_14e_check.py's alone (scratch/ copy, q4_14d_check.py, q4_14c_check.py, q4_14b_check.py,
# q4_14a_check.py and lq_pw04_check.py beside it). The f32 go only after it says PASS and q14e.json is on disk.
# usage (from $LAB): setsid bash scratch/queue_20261207a.sh <package commit> <F commit, full>
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261207a"; [ -e "$Q" ] && { echo "queue dir exists" >&2; exit 1; }; mkdir -p "$Q/X"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
R8="$LAB/runs/q4/gpu_20261205T071812Z"; RD="$LAB/runs/q4/refd_20261204T222613Z"; Q13="$LAB/runs/queue_20261206h"
Q13M="$LAB/runs/queue_20261206n"; PW05="$LAB/runs/queue_20261206m/pw05.json"; Q9B="$LAB/runs/q4/q409b_20261205T061526Z"
Q14C="$LAB/runs/queue_20261206q"; Q14D="$LAB/runs/queue_20261206r"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
PY="$LAB/venv-convert/bin/python"; CK="$LAB/scratch/q4_14e_check.py"; LP="$LAB/runs/q4/long_prompts"
for x in "$F" "$PY"; do [ -x "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }; done
for x in "$CK" "$LAB/scratch/q4_14d_check.py" "$LAB/scratch/q4_14c_check.py" "$LAB/scratch/q4_14b_check.py" "$LAB/scratch/q4_14a_check.py" \
         "$LAB/scratch/lq_pw04_check.py" "$LP/e3_8k.ids" "$LP/e3_12k.ids" "$R8/p1.logits.f32" "$RD/p2.ids" "$Q9B/ids.txt" "$PW05" \
         "$Q13/S_a1.json" "$Q13/S_l.json" "$Q13M/C_a1.json" "$Q13M/C_l.json" "$D/config.json" "$Q14C/P_e3_8k_on_r1.json" \
         "$Q14C/P_e3_12k_on_r1.json" "$Q14D/S_l_p1_r1.json" "$Q14D/P_e3_12k_p1_r1.json"; do
  [ -s "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }
done
free=$(df -BG --output=avail "$Q" | tail -1 | tr -dc 0-9)
[ "$free" -ge 20 ] || { log "only $free GiB free"; log "RESULT not run"; exit 1; }
for p in a1 a2 a3 l; do cp "$Q13/$p.ids" "$Q/$p.ids" || { log "ids copy failed"; log "RESULT not run"; exit 1; }; done
for p in e3_8k e3_12k; do cp "$LP/$p.ids" "$Q/$p.ids" || { log "ids copy failed"; log "RESULT not run"; exit 1; }; done
sha_ok() { [ "$(sha256sum "$1" | cut -d" " -f1)" = "$2" ]; }
sha_ok "$Q/e3_8k.ids" 45e6ef8676d2b80720196caacf3a94d62770e04cc5c97fbf321723d60c73299b \
  && sha_ok "$Q/e3_12k.ids" 1c4892990f11dabad583c8b7904639cc304b4b8f27ee8f22a038c80bab5b8c53 \
  || { log "long prompt sha256 mismatch"; log "RESULT not run"; exit 1; }
cp "$RD/p2.ids" "$Q/X/s.ids" && cp "$Q9B/ids.txt" "$Q/X/l.ids" || { log "ids copy failed"; log "RESULT not run"; exit 1; }
log "package $PC; F $FC $(sha256sum "$F" | cut -c1-16); checker $(sha256sum "$CK" | cut -c1-16)"
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
rcs=0
run() {  # tag, file stem (no /), binary, env assignments separated by spaces (- for none), astral words...
  local tag=$1 stem=$2 bin=$3 ev=$4 used S c; shift 4
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; rcs=1; return; }
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  if [ "$ev" = - ]; then
    timeout 3600 "$bin" "$@" > "$Q/$stem.log" 2>&1; c=$?
  else
    # shellcheck disable=SC2086  # ev is a list of NAME=value words without spaces
    env $ev timeout 3600 "$bin" "$@" > "$Q/$stem.log" 2>&1; c=$?
  fi
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(tail -1 "$Q/$stem.log")"; [ $c = 0 ] || rcs=1
  g "$stem"
}
order() { if [ $(($1 % 2)) = 1 ]; then echo "off on"; else echo "on off"; fi; }
cd "$LAB" || exit 1
g before
run "K selftest" K_selftest "$F" - selftest
for p in s l; do
  run "X $p" "X_$p" "$F" - qwen4-txn "$M" "$Q/X/$p" --tail 64 --state-commit --arms txn,gdn,ple,replay,overrun,hist @"$Q/X/$p.ids"
done
for p in p1 p2 p3; do run "R $p" "R_$p" "$F" - qwen4-gpu "$M" "$Q/R_$p" --teacher "$RD/$p" --generate 32 @"$RD/$p.ids"; done
for p in a1 a2 a3 l; do run "M $p" "M_$p" "$F" - qwen4-spec "$M" mtp "$Q/M_$p" --n 192 --depth 1,2,3,4,5 --hnorm global @"$Q/$p.ids"; done
for k in 1 2 3 4 5; do
  for p in a1 a2 a3 l; do
    for a in $(order $k); do
      if [ $a = off ]; then ev=ASTRAL_HC_TILE=0; else ev=-; fi
      run "S $p $a r$k" "S_${p}_${a}_r$k" "$F" "$ev" qwen4-spec "$M" "$D" "$Q/S_${p}_${a}_r$k" --n 192 @"$Q/$p.ids"
    done
  done
done
for k in 1 2 3; do
  for p in e3_8k e3_12k; do
    for a in $(order $k); do
      if [ $a = off ]; then ev=ASTRAL_HC_TILE=0; else ev=-; fi
      run "P $p $a r$k" "P_${p}_${a}_r$k" "$F" "$ev" qwen4-spec "$M" "$D" "$Q/P_${p}_${a}_r$k" --n 32 @"$Q/$p.ids"
    done
  done
  for p in l e3_12k; do
    for a in $(order $k); do
      if [ $a = off ]; then ev="ASTRAL_P1_PREFILL=all ASTRAL_HC_TILE=0"; else ev=ASTRAL_P1_PREFILL=all; fi
      run "Q $p $a r$k" "Q_${p}_${a}_r$k" "$F" "$ev" qwen4-spec "$M" "$D" "$Q/Q_${p}_${a}_r$k" --n 32 @"$Q/$p.ids"
    done
  done
done
# The verdict is the strict check's alone; the f32 go only after it says PASS and its receipt is on disk.
nice -n 10 "$PY" -I "$CK" "$Q" --q13 "$Q13" --q13m "$Q13M" --r8 "$R8" --pw05 "$PW05" --q14c "$Q14C" --q14d "$Q14D" --rcs "$rcs" --out "$Q/q14e.json" > "$Q/q14e.out" 2>&1; cc=$?
V=$(tail -1 "$Q/q14e.out"); case "$V" in PASS|NO_BENEFIT|FAIL) ;; *) V=FAIL ;; esac
sync
log "Q4-14e strict check rc=$cc: $V"
if [ "$V" = PASS ] && [ "$cc" = 0 ] && [ -s "$Q/q14e.json" ]; then
  rm -f "$Q"/R_p?.*.f32 "$Q"/X/*.f32
  log "f32 deleted (sha256 in q14e.json)"
else
  log "all files kept (strict check $V)"
fi
g after
log "RESULT Q4-14e tiled gated-residual mix verdict $V"
log "QUEUE_DONE"
