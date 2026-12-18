#!/usr/bin/env bash
# Queue 2026-12-06n: Q4-13M native MTP draft (contract: docs/07_tasks.md, Q4 row, Q4-13M).
# F = fork $2 (qwen4-mtp, qwen4-mtp-ref, qwen4-spec <dir> mtp). One GPU job at a time: the GPU must be idle before each
# run, guard runs before and after each; nvidia-smi samples memory every 100 ms; CUDA_MODULE_LOADING=EAGER;
# ASTRAL_SHARED_ROWS and ASTRAL_STATE_COMMIT unset (the fork's defaults; the receipts record the commit mode).
#   A  qwen4-mtp --depth 5 on Q4-08's p1..p3, hidden norm global and stream (the GPU's trunk streams and draft logits)
#   C  qwen4-spec mtp --n 192 on Q4-13's a1 a2 a3 l: hidden norm global and stream x depth 1..5, fresh checks at
#      rounds 0, 7, 15
#   S  timed, 3 rounds: per prompt qwen4-spec mtp (global, depth 1..5, rotated left by the round) and qwen4-spec with
#      the DFlash2 draft, back to back, MTP first in odd rounds, DFlash2 first in even ones
#   X  CPU, after the GPU runs, one at a time, nice 10: qwen4-mtp-ref on every A run, experts nvfp4 and bf16
# The verdict is q4_13m_check.py's alone (scratch/ copy, lq_pw04_check.py beside it); its receipt q13m.json is written
# (tmp, fsync, rename) before anything is deleted. After a PASS the f32 / f64 go (sha256 in q13m.json); otherwise
# everything stays.
# usage (from $LAB): setsid bash scratch/queue_20261206n.sh <package commit> <F commit, full>
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261206n"; [ -e "$Q" ] && { echo "queue dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
RD="$LAB/runs/q4/refd_20261204T222613Z"; Q13="$LAB/runs/queue_20261206h"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
PY="$LAB/venv-convert/bin/python"; CK="$LAB/scratch/q4_13m_check.py"
for x in "$F" "$PY"; do [ -x "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }; done
for x in "$CK" "$LAB/scratch/lq_pw04_check.py" "$RD/p1.ids" "$RD/p2.ids" "$RD/p3.ids" "$Q13/S_a1.json" "$Q13/S_l.json" \
         "$D/config.json" "$M/config.json"; do
  [ -s "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }
done
free=$(df -BG --output=avail "$Q" | tail -1 | tr -dc 0-9)
[ "$free" -ge 10 ] || { log "only $free GiB free"; log "RESULT not run"; exit 1; }
for p in a1 a2 a3 l; do cp "$Q13/$p.ids" "$Q/$p.ids" || { log "ids copy failed"; log "RESULT not run"; exit 1; }; done
for p in p1 p2 p3; do cp "$RD/$p.ids" "$Q/$p.ids" || { log "ids copy failed"; log "RESULT not run"; exit 1; }; done
log "package $PC; F $FC $(sha256sum "$F" | cut -c1-16); checker $(sha256sum "$CK" | cut -c1-16)"
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
rcs=0
run() {  # tag, file stem (no /), astral words...
  local tag=$1 stem=$2 used S c; shift 2
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; rcs=1; return; }
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  timeout 3600 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(tail -1 "$Q/$stem.log")"; [ $c = 0 ] || rcs=1
  g "$stem"
}
cpu() {  # tag, file stem, astral words...
  local tag=$1 stem=$2 c; shift 2
  nice -n 10 timeout 7200 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
  log "$tag rc=$c: $(tail -1 "$Q/$stem.log")"; [ $c = 0 ] || rcs=1
}
cd "$LAB" || exit 1
g before
for p in p1 p2 p3; do
  for h in global stream; do run "A $p $h" "A_${p}_$h" qwen4-mtp "$M" "$Q/A_${p}_$h" --depth 5 --hnorm $h @"$Q/$p.ids"; done
done
for p in a1 a2 a3 l; do
  run "C $p" "C_$p" qwen4-spec "$M" mtp "$Q/C_$p" --n 192 --depth 1,2,3,4,5 --hnorm global,stream --fresh-check 0,7,15 @"$Q/$p.ids"
done
for k in 1 2 3; do
  if [ $((k % 2)) = 1 ]; then order="mtp df2"; else order="df2 mtp"; fi
  for p in a1 a2 a3 l; do
    for a in $order; do
      if [ $a = mtp ]; then
        run "S $p mtp r$k" "S_${p}_mtp_r$k" qwen4-spec "$M" mtp "$Q/S_${p}_mtp_r$k" --n 192 --depth 1,2,3,4,5 --hnorm global --rotate $k @"$Q/$p.ids"
      else
        run "S $p df2 r$k" "S_${p}_df2_r$k" qwen4-spec "$M" "$D" "$Q/S_${p}_df2_r$k" --n 192 @"$Q/$p.ids"
      fi
    done
  done
done
for p in p1 p2 p3; do
  for h in global stream; do
    for e in nvfp4 bf16; do cpu "X $p $h $e" "X_${p}_${h}_$e" qwen4-mtp-ref "$M" "$Q/A_${p}_$h" --experts $e; done
  done
done
# The verdict is the strict check's alone; the f32 / f64 go only after it says PASS and its receipt is on disk.
nice -n 10 "$PY" -I "$CK" "$Q" --q13 "$Q13" --rcs "$rcs" --out "$Q/q13m.json" > "$Q/q13m.out" 2>&1; cc=$?
V=$(tail -1 "$Q/q13m.out"); case "$V" in PASS|FAIL) ;; *) V=FAIL ;; esac
sync
log "Q4-13M strict check rc=$cc: $V"
if [ "$V" = PASS ] && [ "$cc" = 0 ] && [ -s "$Q/q13m.json" ]; then
  rm -f "$Q"/A_*.f32 "$Q"/A_*.f64
  log "f32 / f64 deleted (sha256 in q13m.json)"
else
  log "all files kept (strict check $V)"
fi
g after
log "RESULT Q4-13M native MTP verdict $V"
log "QUEUE_DONE"
