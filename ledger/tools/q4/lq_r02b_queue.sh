#!/usr/bin/env bash
# Queue 2026-12-06l (v3.0.216): LQ-R02b routing evidence for the fixed-T loop's free-run jumps, P0 (contract:
# docs/07_tasks.md, LQ row, R02b, v3.0.216). F = fork $2 (qwen4-gpu --router, qwen4-loop-ref --router).
# One GPU job at a time; before each GPU run the GPU must be idle and guard must pass, after it guard again;
# nvidia-smi samples memory every 100 ms. The CPU runs come after the GPU runs, one at a time, nice 10.
#   B  Q4-08 p1..p3 as R01 ran them (capacity 8192, --teacher, --generate 32): t1 with the refd teacher, t2 / t3
#      with R00's T2 / T3 as teacher and --router; all R01's sha256
#   N  R02's five loop faults (rem, unfolded, norm, nomix, shared) at T2 and T3 on p1..p3, --router; R02's sha256
#   C  qwen4-loop-ref --passes 2 / 3 --router on p1..p3 (the CPU reference; logits / layers are R00's oracle bytes)
# The verdict is lq_r02b_check.py's alone (scratch/ copy, with lq_r01_check.py and q4_kept.py beside it); its receipt
# r02b.json is written (tmp, fsync, rename) before anything is deleted. After a PASS every f32 / f64 of the queue goes
# (sha256 in r02b.json); on FAIL, a crash or a missing receipt everything stays.
# usage (from $LAB): setsid bash scratch/queue_20261206l.sh <package commit> <F commit, full>
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261206l"; [ -e "$Q" ] && { echo "queue dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
B0="$LAB/runs/queue_20261206b"; G="$LAB/runs/queue_20261206g"; I="$LAB/runs/queue_20261206i"
O="$LAB/runs/q4/lqref_20261206T034925Z"; RD="$LAB/runs/q4/refd_20261204T222613Z"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; LQ="$LAB/dl_lq_7b08957d"
PY="$LAB/venv-convert/bin/python"; CK="$LAB/scratch/lq_r02b_check.py"
for x in "$F" "$PY"; do [ -x "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }; done
for x in "$CK" "$LAB/scratch/lq_r01_check.py" "$LAB/scratch/q4_kept.py" "$O/r00.json" "$G/r01_recheck.json" "$I/q02.json" \
         "$B0/p1_t1.json" "$RD/p1.ids" "$RD/p1.logits.f32" "$O/p2_t3.layers.f32" "$LQ/ckpt_best.safetensors"; do
  [ -s "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }
done
free=$(df -BG --output=avail "$Q" | tail -1 | tr -dc 0-9)
[ "$free" -ge 20 ] || { log "only $free GiB free"; log "RESULT not run"; exit 1; }
log "package $PC; F $FC $(sha256sum "$F" | cut -c1-16); checker $(sha256sum "$CK" | cut -c1-16)"
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
cd "$LAB" || exit 1
g before
rcs=0
run() {  # tag, file stem, words after <dir> <out> of qwen4-gpu
  local tag=$1 stem=$2 used S c; shift 2
  g "$stem.0"
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  if [ "$used" -ge 1024 ]; then log "$tag rc=98: GPU busy ($used MiB used)"; rcs=1; return; fi
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  timeout 3600 "$F" qwen4-gpu "$M" "$Q/$stem" "$@" > "$Q/$stem.log" 2>&1; c=$?
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(tail -1 "$Q/$stem.log")"
  [ $c = 0 ] || rcs=1
  g "$stem.1"
}
crun() {  # tag, file stem, words after <dir> <loop dir> <out> of qwen4-loop-ref
  local tag=$1 stem=$2 c; shift 2
  nice -n 10 timeout 3600 "$F" qwen4-loop-ref "$M" "$LQ" "$Q/$stem" "$@" > "$Q/$stem.log" 2>&1; c=$?
  log "$tag rc=$c: $(tail -1 "$Q/$stem.log")"
  [ $c = 0 ] || rcs=1
}
for p in p1 p2 p3; do
  ids="@$RD/$p.ids"
  run "B $p t1" "B_${p}_t1" --loop "$LQ" --passes 1 --teacher "$RD/$p" --generate 32 "$ids"
  run "B $p t2" "B_${p}_t2" --loop "$LQ" --passes 2 --teacher "$O/${p}_t2" --generate 32 --router "$ids"
  run "B $p t3" "B_${p}_t3" --loop "$LQ" --passes 3 --teacher "$O/${p}_t3" --generate 32 --router "$ids"
done
for f in rem unfolded norm nomix shared; do
  for p in p1 p2 p3; do
    for t in 2 3; do
      run "N $f $p t$t" "N_${f}_${p}_t$t" --loop "$LQ" --passes $t --loop-fault $f --teacher "$O/${p}_t$t" --generate 32 --router @"$RD/$p.ids"
    done
  done
done
g gpu_done
for p in p1 p2 p3; do
  for t in 2 3; do
    crun "C $p t$t" "C_${p}_t$t" --passes $t --router @"$RD/$p.ids"
  done
done
# The verdict is the strict check's alone; the raw files go only after it says PASS and its receipt is on disk.
nice -n 10 "$PY" -I "$CK" "$Q" --oracle "$O" --r00q "$B0" --ref "$RD" --r01 "$G/r01_recheck.json" --r02 "$I/q02.json" --rcs "$rcs" \
  --out "$Q/r02b.json" > "$Q/r02b.out" 2>&1; cc=$?
V=$(tail -1 "$Q/r02b.out"); { [ "$cc" = 0 ] && [ "$V" = PASS ]; } || V=FAIL
sync
log "R02b strict check rc=$cc: $V"
if [ "$V" = PASS ] && [ -s "$Q/r02b.json" ]; then
  rm -f "$Q"/*.f32 "$Q"/*.f64
  log "f32 / f64 deleted (sha256 in r02b.json)"
else
  log "all files kept (strict check $V)"
fi
g after
log "RESULT LQ-R02b routing evidence verdict $V"
log "QUEUE_DONE"
