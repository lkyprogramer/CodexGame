#!/usr/bin/env bash
# Queue 2026-12-06m (v3.0.217): LQ-PW05 state-only commit (contract: docs/07_tasks.md, LQ row, PW05, v3.0.217).
# F = fork $2 (CommitMode::StateOnly; ASTRAL_STATE_COMMIT; qwen4-txn --state-commit and the arms overrun, hist). One GPU
# job at a time: the GPU must be idle before each run, guard runs before and after each; nvidia-smi samples memory every
# 100 ms; CUDA_MODULE_LOADING=EAGER; ASTRAL_SHARED_ROWS unset (the 8:2048 default).
#   K  astral selftest
#   X  qwen4-txn --state-commit --tail 64 on s (Q4-08 p2) and l (the Q4-09b prompt): the trunk (b) with the arms txn,
#      gdn, ple, replay, overrun, hist; --loop --passes 2 / 3 (t2, t3) with pass as well
#   Y  the same runs in replay mode, arm txn only
#   R  Q4-08's p1..p3 through qwen4-gpu (--teacher, --generate 32) under ASTRAL_STATE_COMMIT=1: R8's sha256
#   S  qwen4-spec --n 192 on Q4-13's a1 a2 a3 l, arms replay (ASTRAL_STATE_COMMIT=0) and state (=1), 5 rounds; each
#      prompt's two arms run back to back, replay first in odd rounds, state first in even ones; S starts only after
#      queue 2026-12-06l (CPU references) has finished
# The verdict is lq_pw05_check.py's alone (scratch/ copy, with q4_12_check.py and lq_pw04_check.py beside it). The f32 go
# only after it says PASS and pw05.json is on disk (their sha256 are in it); otherwise everything stays.
# usage (from $LAB): setsid bash scratch/queue_20261206m.sh <package commit> <F commit, full>
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261206m"; [ -e "$Q" ] && { echo "queue dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
R8="$LAB/runs/q4/gpu_20261205T071812Z"; RD="$LAB/runs/q4/refd_20261204T222613Z"; Q13="$LAB/runs/queue_20261206h"
Q9B="$LAB/runs/q4/q409b_20261205T061526Z"; LQ="$LAB/dl_lq_7b08957d"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
PY="$LAB/venv-convert/bin/python"; CK="$LAB/scratch/lq_pw05_check.py"
for x in "$F" "$PY"; do [ -x "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }; done
for x in "$CK" "$LAB/scratch/q4_12_check.py" "$LAB/scratch/lq_pw04_check.py" "$R8/p1.logits.f32" "$RD/p2.ids" "$Q9B/ids.txt" \
         "$Q13/S_a1.json" "$Q13/S_l.json" "$D/config.json" "$LQ/ckpt_best.safetensors"; do
  [ -s "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }
done
free=$(df -BG --output=avail "$Q" | tail -1 | tr -dc 0-9)
[ "$free" -ge 30 ] || { log "only $free GiB free"; log "RESULT not run"; exit 1; }
for p in a1 a2 a3 l; do cp "$Q13/$p.ids" "$Q/$p.ids" || { log "ids copy failed"; log "RESULT not run"; exit 1; }; done
for m in X Y; do
  for pl in b t2 t3; do
    mkdir -p "$Q/${m}_$pl" && cp "$RD/p2.ids" "$Q/${m}_$pl/s.ids" && cp "$Q9B/ids.txt" "$Q/${m}_$pl/l.ids" || { log "ids copy failed"; log "RESULT not run"; exit 1; }
  done
done
log "package $PC; F $FC $(sha256sum "$F" | cut -c1-16); checker $(sha256sum "$CK" | cut -c1-16)"
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
rcs=0
run() {  # tag, file stem (no /), ASTRAL_STATE_COMMIT (- for unset), astral words...
  local tag=$1 stem=$2 sc=$3 used S c; shift 3
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; rcs=1; return; }
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  if [ "$sc" = - ]; then
    timeout 3600 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
  else
    ASTRAL_STATE_COMMIT=$sc timeout 3600 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
  fi
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(tail -1 "$Q/$stem.log")"; [ $c = 0 ] || rcs=1
  g "$stem"
}
cd "$LAB" || exit 1
g before
run "K selftest" K_selftest - selftest
for pl in b t2 t3; do
  if [ $pl = b ]; then lp=(); xa=txn,gdn,ple,replay,overrun,hist; else lp=(--loop "$LQ" --passes "${pl#t}"); xa=txn,gdn,ple,replay,pass,overrun,hist; fi
  for p in s l; do
    run "X $pl $p" "X_${pl}_$p" - qwen4-txn "$M" "$Q/X_$pl/$p" --tail 64 --state-commit "${lp[@]}" --arms "$xa" @"$Q/X_$pl/$p.ids"
    run "Y $pl $p" "Y_${pl}_$p" - qwen4-txn "$M" "$Q/Y_$pl/$p" --tail 64 "${lp[@]}" --arms txn @"$Q/Y_$pl/$p.ids"
  done
done
for p in p1 p2 p3; do run "R $p" "R_$p" 1 qwen4-gpu "$M" "$Q/R_$p" --teacher "$RD/$p" --generate 32 @"$RD/$p.ids"; done
# S is timed: it starts only after queue 2026-12-06l (CPU references and its checker) is done.
QL="$LAB/runs/queue_20261206l/STATUS"
if [ -e "$QL" ] && ! grep -q QUEUE_DONE "$QL"; then
  log "waiting for queue 2026-12-06l before S"
  while ! grep -q QUEUE_DONE "$QL"; do sleep 30; done
  log "queue 2026-12-06l done"
fi
for k in 1 2 3 4 5; do
  if [ $((k % 2)) = 1 ]; then order="replay state"; else order="state replay"; fi
  for p in a1 a2 a3 l; do
    for a in $order; do
      if [ $a = replay ]; then sc=0; else sc=1; fi
      run "S $p $a r$k" "S_${p}_${a}_r$k" $sc qwen4-spec "$M" "$D" "$Q/S_${p}_${a}_r$k" --n 192 @"$Q/$p.ids"
    done
  done
done
# The verdict is the strict check's alone; the f32 go only after it says PASS and its receipt is on disk.
nice -n 10 "$PY" -I "$CK" "$Q" --r8 "$R8" --q13 "$Q13" --rcs "$rcs" --out "$Q/pw05.json" > "$Q/pw05.out" 2>&1; cc=$?
V=$(tail -1 "$Q/pw05.out"); case "$V" in PASS|NO_BENEFIT|FAIL) ;; *) V=FAIL ;; esac
sync
log "PW05 strict check rc=$cc: $V"
if [ "$V" = PASS ] && [ "$cc" = 0 ] && [ -s "$Q/pw05.json" ]; then
  rm -f "$Q"/R_p?.*.f32 "$Q"/[XY]_*/*.f32
  log "f32 deleted (sha256 in pw05.json)"
else
  log "all files kept (strict check $V)"
fi
g after
log "RESULT LQ-PW05 state-only commit verdict $V"
log "QUEUE_DONE"
