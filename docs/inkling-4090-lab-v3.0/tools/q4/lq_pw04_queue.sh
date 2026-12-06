#!/usr/bin/env bash
# Queue 2026-12-06k (v3.0.214): LQ-PW04, the shared-matrix BF16 GEMV (contract: docs/07_tasks.md, LQ row, PW04,
# v3.0.214). F = fork $2. One GPU job at a time: the GPU must be idle before each run and guard runs before and after
# each; CUDA_MODULE_LOADING=EAGER.
#   K  astral selftest; kbench bf16-shared on the LM head shape (248320 x 2048) at 2, 3, 5, 8 slots, B 8
#   R  Q4-08's p1..p3 through qwen4-gpu (--teacher, --generate 32) with ASTRAL_SHARED_ROWS=8:0: R8's sha256
#   S  qwen4-spec --n 192 on Q4-13's a1 a2 a3 l, arms off / 8:4096 / 8:2048, 5 rounds; in round k the arms rotate by
#      k - 1 and each prompt's three arms run back to back
# The verdict is lq_pw04_check.py's alone (scratch/ copy). R's f32 go only after it says PASS and pw04.json is on
# disk (their sha256 are in it); on NO_BENEFIT, FAIL, a crash or a missing receipt everything stays.
# usage (from $LAB): setsid bash scratch/queue_20261206k.sh <package commit> <F commit, full>
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261206k"; [ -e "$Q" ] && { echo "queue dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
R8="$LAB/runs/q4/gpu_20261205T071812Z"; RD="$LAB/runs/q4/refd_20261204T222613Z"; Q13="$LAB/runs/queue_20261206h"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
PY="$LAB/venv-convert/bin/python"; CK="$LAB/scratch/lq_pw04_check.py"
for x in "$F" "$PY"; do [ -x "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }; done
for x in "$R8/p1.logits.f32" "$RD/p1.ids" "$Q13/S_a1.json" "$Q13/S_l.json" "$D/config.json" "$CK"; do
  [ -s "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }
done
for p in a1 a2 a3 l; do cp "$Q13/$p.ids" "$Q/$p.ids" || { log "ids copy failed"; log "RESULT not run"; exit 1; }; done
log "package $PC; F $FC $(sha256sum "$F" | cut -c1-16); checker $(sha256sum "$CK" | cut -c1-16)"
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
rcs=0
run() {  # tag, file stem, shared setting (off or B:min_n), astral words...
  local tag=$1 stem=$2 sh=$3 used c; shift 3
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; rcs=1; return; }
  if [ "$sh" = off ]; then
    timeout 3600 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
  else
    ASTRAL_SHARED_ROWS=$sh timeout 3600 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
  fi
  log "$tag rc=$c: $(tail -1 "$Q/$stem.log")"; [ $c = 0 ] || rcs=1
  g "$stem"
}
cd "$LAB" || exit 1
g before
run "K selftest" K_selftest off selftest
for s in 2 3 5 8; do run "K kb$s" "K_kb$s" off kbench bf16-shared 248320 2048 "$s" 8 20 5; done
for p in p1 p2 p3; do run "R $p" "R_$p" 8:0 qwen4-gpu "$M" "$Q/R_$p" --teacher "$RD/$p" --generate 32 @"$RD/$p.ids"; done
ARMS=(off 4096 2048)
for k in 1 2 3 4 5; do
  for p in a1 a2 a3 l; do
    for i in 0 1 2; do
      a=${ARMS[$(( (i + k - 1) % 3 ))]}
      if [ "$a" = off ]; then sh=off; else sh="8:$a"; fi
      run "S $p $a r$k" "S_${p}_${a}_r$k" "$sh" qwen4-spec "$M" "$D" "$Q/S_${p}_${a}_r$k" --n 192 @"$Q/$p.ids"
    done
  done
done
# The verdict is the strict check's alone; R's f32 go only after it says PASS and its receipt is on disk.
"$PY" -I "$CK" "$Q" --r8 "$R8" --q13 "$Q13" --rcs "$rcs" --out "$Q/pw04.json" > "$Q/pw04.out" 2>&1; cc=$?
V=$(tail -1 "$Q/pw04.out"); case "$V" in PASS|NO_BENEFIT|FAIL) ;; *) V=FAIL ;; esac
sync
log "PW04 strict check rc=$cc: $V"
if [ "$V" = PASS ] && [ "$cc" = 0 ] && [ -s "$Q/pw04.json" ]; then
  rm -f "$Q"/R_p?.*.f32
  log "R f32 deleted (sha256 in pw04.json)"
else
  log "all files kept (strict check $V)"
fi
g after
log "RESULT LQ-PW04 shared-matrix BF16 GEMV verdict $V"
log "QUEUE_DONE"
