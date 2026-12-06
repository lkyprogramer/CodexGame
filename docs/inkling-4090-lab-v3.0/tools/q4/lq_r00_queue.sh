#!/usr/bin/env bash
# Queue 2026-12-06b (v3.0.199): LQ-R00 math reference on real weights, CPU only (contract: docs/07_tasks.md, LQ row,
# R00, v3.0.199). F = fork $2 (qwen4-ref, qwen4-loop-ref). Per Q4-08 prompt p1..p3 (refd ids), nice 10, one run at a time:
#   r   qwen4-ref (the trunk)          t1 qwen4-loop-ref --passes 1    a2 --passes 2 --anchor-only
#   t2  --passes 2                      t3 --passes 3                    n3 --passes 3 --s-hat mul_ref_rms
# The verdict is lq_r00_ref_check.py's alone (scratch/ copy); its receipt r00.json is written (tmp, fsync, rename) before
# anything is deleted. After a PASS the control runs' raw files (r, t1, a2, n3) are deleted, sha256 kept; t2 / t3 stay as
# the R01 oracle and move to runs/q4/lqref_<stamp>. On FAIL, a crash or a missing receipt everything stays.
# usage (from $LAB): setsid bash scratch/queue_20261206b.sh <package commit> <F commit, full>
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261206b"; [ -e "$Q" ] && { echo "queue dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
RD="$LAB/runs/q4/refd_20261204T222613Z"; P0="$LAB/runs/q4/gpu_20261205T071812Z/cmp.json"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; LQ="$LAB/dl_lq_7b08957d"
PY="$LAB/venv-convert/bin/python"; CK="$LAB/scratch/lq_r00_ref_check.py"
for x in "$F" "$PY"; do [ -x "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }; done
for x in "$RD/p1.ids" "$RD/p1.logits.f32" "$P0" "$LQ/ckpt_best.safetensors" "$LQ/ckpt_best.json" "$CK"; do [ -s "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }; done
log "package $PC; F $FC $(sha256sum "$F" | cut -c1-16)"
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
cd "$LAB" || exit 1
g before
rcs=0
run() {  # prompt, arm, command words...
  local p=$1 a=$2; shift 2
  nice -n 10 timeout 7200 "$F" "$@" > "$Q/${p}_$a.log" 2>&1; local c=$?
  log "$p $a rc=$c: $(tail -1 "$Q/${p}_$a.log")"; [ $c = 0 ] || rcs=1
}
for p in p1 p2 p3; do
  ids="@$RD/$p.ids"
  run "$p" r qwen4-ref "$M" "$Q/${p}_r" "$ids"
  run "$p" t1 qwen4-loop-ref "$M" "$LQ" "$Q/${p}_t1" --passes 1 "$ids"
  run "$p" a2 qwen4-loop-ref "$M" "$LQ" "$Q/${p}_a2" --passes 2 --anchor-only "$ids"
  run "$p" t2 qwen4-loop-ref "$M" "$LQ" "$Q/${p}_t2" --passes 2 "$ids"
  run "$p" t3 qwen4-loop-ref "$M" "$LQ" "$Q/${p}_t3" --passes 3 "$ids"
  run "$p" n3 qwen4-loop-ref "$M" "$LQ" "$Q/${p}_n3" --passes 3 --s-hat mul_ref_rms "$ids"
done
g runs
# The verdict is the strict check's alone; the raw files go only after it says PASS and its receipt is on disk.
"$PY" -I "$CK" "$Q" --ref "$RD" --p0 "$P0" --rcs "$rcs" --out "$Q/r00.json" > "$Q/r00.out" 2>&1; cc=$?
V=$(tail -1 "$Q/r00.out"); { [ "$cc" = 0 ] && [ "$V" = PASS ]; } || V=FAIL
sync
log "R00 strict check rc=$cc: $V"
if [ "$V" = PASS ] && [ -s "$Q/r00.json" ]; then
  rm -f "$Q"/p?_r.*.f32 "$Q"/p?_t1.*.f32 "$Q"/p?_a2.*.f32 "$Q"/p?_n3.*.f32
  O="$LAB/runs/q4/lqref_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" && mv "$Q"/p?_t2.* "$Q"/p?_t3.* "$O"/ && cp "$Q/r00.json" "$O"/
  log "control runs' f32 deleted (sha256 in r00.json); T2 / T3 oracle kept in $O"
else
  log "all f32 kept (strict check $V)"
fi
g after
log "RESULT LQ-R00 math reference verdict $V"
log "QUEUE_DONE"
