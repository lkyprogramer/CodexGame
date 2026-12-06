#!/usr/bin/env bash
# Queue 2026-12-06i (v3.0.211): LQ-R02 fidelity and state of the fixed-T loop on the GPU session, P0 (contract:
# docs/07_tasks.md, LQ row, R02, v3.0.211). F = fork $2 (LoopFault / --loop-fault, qwen4-txn --loop, the txn arm pass).
# One GPU job at a time; before each GPU run the GPU must be idle and guard must pass, after it guard again;
# nvidia-smi samples memory every 100 ms.
#   R  Q4-08 p1..p3 trunk (--teacher, --generate 32): R8's sha256
#   S  Q4-08 p1..p3 as R01 ran them (capacity 8192, --teacher, --generate 32): b trunk and t1 with the refd teacher,
#      t2 / t3 with R00's T2 / T3 as teacher; L t3_16 (T3 on R01's l16, visits 3, 44, 47, 71): all R01's sha256
#   N  the five loop faults (rem, unfolded, norm, nomix, shared) at T2 and T3 on p1..p3, R00's teacher, --generate 32
#   X  qwen4-txn --loop --passes 2 / 3 on s (Q4-08 p2) and l (the Q4-09b prompt) with the arms txn, gdn, ple, replay, pass
# The verdict is lq_r02_check.py's alone (scratch/ copy, with lq_r01_check.py, q4_12_check.py and q4_kept.py beside it);
# its receipt q02.json is written (tmp, fsync, rename) before anything is deleted. After a PASS every f32 / u32 of the
# queue goes (sha256 in q02.json); on FAIL, a crash or a missing receipt everything stays.
# usage (from $LAB): setsid bash scratch/queue_20261206i.sh <package commit> <F commit, full>
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261206i"; [ -e "$Q" ] && { echo "queue dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
B="$LAB/runs/queue_20261206b"; G="$LAB/runs/queue_20261206g"; O="$LAB/runs/q4/lqref_20261206T034925Z"
RD="$LAB/runs/q4/refd_20261204T222613Z"; R8="$LAB/runs/q4/gpu_20261205T071812Z"; Q9B="$LAB/runs/q4/q409b_20261205T061526Z"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; LQ="$LAB/dl_lq_7b08957d"
PY="$LAB/venv-convert/bin/python"; CK="$LAB/scratch/lq_r02_check.py"
for x in "$F" "$PY"; do [ -x "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }; done
for x in "$CK" "$LAB/scratch/lq_r01_check.py" "$LAB/scratch/q4_12_check.py" "$LAB/scratch/q4_kept.py" "$O/r00.json" "$G/r01_recheck.json" \
         "$G/l16.ids" "$RD/p2.ids" "$Q9B/ids.txt" "$R8/p1.logits.f32" "$LQ/ckpt_best.safetensors"; do
  [ -s "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }
done
log "package $PC; F $FC $(sha256sum "$F" | cut -c1-16); checker $(sha256sum "$CK" | cut -c1-16)"
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
cd "$LAB" || exit 1
g before
rcs=0
run() {  # tag, file stem, command (qwen4-gpu / qwen4-txn), words after <dir> <out>...
  local tag=$1 stem=$2 cmd=$3 used S c gs; shift 3
  gs=${stem//\//_}
  g "$gs.0"
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  if [ "$used" -ge 1024 ]; then log "$tag rc=98: GPU busy ($used MiB used)"; rcs=1; return; fi
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  timeout 3600 "$F" "$cmd" "$M" "$Q/$stem" "$@" > "$Q/$stem.log" 2>&1; c=$?
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(tail -1 "$Q/$stem.log")"
  [ $c = 0 ] || rcs=1
  g "$gs.1"
}
for p in p1 p2 p3; do
  run "R $p" "r_$p" qwen4-gpu --teacher "$RD/$p" --generate 32 @"$RD/$p.ids"
done
for p in p1 p2 p3; do
  ids="@$RD/$p.ids"
  run "S $p b" "S_${p}_b" qwen4-gpu --teacher "$RD/$p" --generate 32 "$ids"
  run "S $p t1" "S_${p}_t1" qwen4-gpu --loop "$LQ" --passes 1 --teacher "$RD/$p" --generate 32 "$ids"
  run "S $p t2" "S_${p}_t2" qwen4-gpu --loop "$LQ" --passes 2 --teacher "$O/${p}_t2" --generate 32 "$ids"
  run "S $p t3" "S_${p}_t3" qwen4-gpu --loop "$LQ" --passes 3 --teacher "$O/${p}_t3" --generate 32 "$ids"
done
free=$(df -BG --output=avail "$Q" | tail -1 | tr -dc 0-9)
[ "$free" -ge 30 ] || { log "only $free GiB free"; log "RESULT not run"; exit 1; }
run "L t3_16" L_t3_16 qwen4-gpu --loop "$LQ" --passes 3 --capacity 16384 --dump-layers 3,44,47,71 --tmax 128 @"$G/l16.ids"
for f in rem unfolded norm nomix shared; do
  for p in p1 p2 p3; do
    for t in 2 3; do
      run "N $f $p t$t" "N_${f}_${p}_t$t" qwen4-gpu --loop "$LQ" --passes $t --loop-fault $f --teacher "$O/${p}_t$t" --generate 32 @"$RD/$p.ids"
    done
  done
done
for t in 2 3; do
  mkdir -p "$Q/x$t" && cp "$RD/p2.ids" "$Q/x$t/s.ids" && cp "$Q9B/ids.txt" "$Q/x$t/l.ids" || { log "ids copy failed"; rcs=1; }
  for p in s l; do
    run "X x$t $p" "x$t/$p" qwen4-txn --loop "$LQ" --passes $t --arms txn,gdn,ple,replay,pass @"$Q/x$t/$p.ids"
  done
done
g runs
# The verdict is the strict check's alone; the raw files go only after it says PASS and its receipt is on disk.
"$PY" -I "$CK" "$Q" --oracle "$O" --r00q "$B" --ref "$RD" --r01 "$G/r01_recheck.json" --r8 "$R8" --rcs "$rcs" --out "$Q/q02.json" > "$Q/q02.out" 2>&1; cc=$?
V=$(tail -1 "$Q/q02.out"); { [ "$cc" = 0 ] && [ "$V" = PASS ]; } || V=FAIL
sync
log "R02 strict check rc=$cc: $V"
if [ "$V" = PASS ] && [ -s "$Q/q02.json" ]; then
  rm -f "$Q"/*.f32 "$Q"/*.u32 "$Q"/x?/*.f32
  log "f32 / u32 deleted (sha256 in q02.json)"
else
  log "all files kept (strict check $V)"
fi
g after
log "RESULT LQ-R02 loop fidelity and state verdict $V"
log "QUEUE_DONE"
