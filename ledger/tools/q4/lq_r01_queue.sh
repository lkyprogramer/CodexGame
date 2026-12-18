#!/usr/bin/env bash
# Queue 2026-12-06g (v3.0.206): LQ-R01 fixed-T loop on the GPU session, P0 (contract: docs/07_tasks.md, LQ row, R01,
# v3.0.206). F = fork $2 (qwen4-gpu --loop / --passes, qwen4-ref --layer). Runs only after R00 (queue 2026-12-06b)
# ended with RESULT PASS; its oracle dir comes from R00's STATUS. One GPU job at a time; before each GPU run the GPU
# must be idle and guard must pass, after it guard again; nvidia-smi samples memory every 100 ms.
#   S  Q4-08 p1..p3 (capacity 8192, --teacher, --generate 32): b trunk and t1 with the refd teacher, t2 / t3 with
#      R00's T2 / T3 as teacher
#   L  l16 = the first 16,384 ids of the longest en e1l job of the Q4-09 plan, l8 its first 8,192: the dumps that
#      lq_r01_check.py lists (trunk and T1 at 16K; T2, T3; T3 at --tmax 1 / 171; T1, T3 at 8K)
#   ref47 (CPU, nice 19): qwen4-ref --layer 15 on the input of T3's visit 47, empty state
# The verdict is lq_r01_check.py's alone (scratch/ copy); its receipt r01.json is written (tmp, fsync, rename) before
# anything is deleted. After a PASS the long dumps, ref47 and the b / t1 f32 go (sha256 in r01.json) and the t2 / t3
# runs move to runs/q4/lqgpu_<stamp>; on FAIL, a crash or a missing receipt everything stays.
# usage (from $LAB): setsid bash scratch/queue_20261206g.sh <package commit> <F commit, full>
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261206g"; [ -e "$Q" ] && { echo "queue dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
B="$LAB/runs/queue_20261206b"; RD="$LAB/runs/q4/refd_20261204T222613Z"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; LQ="$LAB/dl_lq_7b08957d"
PY="$LAB/venv-convert/bin/python"; CK="$LAB/scratch/lq_r01_check.py"
R9=$(cat "$LAB/runs/q4/LATEST_Q409" 2>/dev/null)
for x in "$F" "$PY"; do [ -x "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }; done
for x in "$CK" "$LAB/scratch/q4_kept.py" "$R9/e1.all.jobs.jsonl" "$LQ/ckpt_best.safetensors"; do [ -s "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }; done
log "package $PC; F $FC $(sha256sum "$F" | cut -c1-16)"
while ! grep -q QUEUE_DONE "$B/STATUS" 2>/dev/null; do sleep 60; done
grep -q "RESULT LQ-R00 math reference verdict PASS" "$B/STATUS" || { log "R00 is not PASS"; log "RESULT not run"; exit 1; }
O=$(sed -n 's/.*T2 \/ T3 oracle kept in \(.*\)$/\1/p' "$B/STATUS" | tail -1)
[ -s "$O/r00.json" ] || { log "no R00 oracle dir"; log "RESULT not run"; exit 1; }
"$PY" -I -c 'import json, sys
jobs = [json.loads(l) for l in open(sys.argv[1]) if l.strip()]
j = max((j for j in jobs if j["kind"] == "e1l" and "/en/" in j["item"]), key=lambda j: len(j["ids"]))
assert len(j["ids"]) >= 16384, len(j["ids"])
for n, out in ((16384, sys.argv[2]), (8192, sys.argv[3])):
    open(out, "w").write(" ".join(map(str, j["ids"][:n])) + "\n")
print(j["item"], len(j["ids"]))' "$R9/e1.all.jobs.jsonl" "$Q/l16.ids" "$Q/l8.ids" > "$Q/prompt.txt" || { log "prompt failed"; log "RESULT not run"; exit 1; }
log "R00 oracle $O; prompt $(cat "$Q/prompt.txt"); l16 $(wc -w < "$Q/l16.ids") ids, l8 $(wc -w < "$Q/l8.ids")"
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
cd "$LAB" || exit 1
g before
rcs=0
gpu() {  # tag, file stem, qwen4-gpu words after <dir> <out>...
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
for p in p1 p2 p3; do
  ids="@$RD/$p.ids"
  gpu "S $p b" "S_${p}_b" --teacher "$RD/$p" --generate 32 "$ids"
  gpu "S $p t1" "S_${p}_t1" --loop "$LQ" --passes 1 --teacher "$RD/$p" --generate 32 "$ids"
  gpu "S $p t2" "S_${p}_t2" --loop "$LQ" --passes 2 --teacher "$O/${p}_t2" --generate 32 "$ids"
  gpu "S $p t3" "S_${p}_t3" --loop "$LQ" --passes 3 --teacher "$O/${p}_t3" --generate 32 "$ids"
done
free=$(df -BG --output=avail "$Q" | tail -1 | tr -dc 0-9)
[ "$free" -ge 40 ] || { log "only $free GiB free for the long dumps"; log "RESULT not run"; exit 1; }
l16="@$Q/l16.ids"; l8="@$Q/l8.ids"
gpu "L b16" L_b16 --capacity 16384 --dump-layers 3,39 --tmax 128 "$l16"
gpu "L t1_16" L_t1_16 --loop "$LQ" --passes 1 --capacity 16384 --dump-layers 3,39 --tmax 128 "$l16"
gpu "L t2_16" L_t2_16 --loop "$LQ" --passes 2 --capacity 16384 --dump-layers 3,28,31,55 --tmax 128 "$l16"
gpu "L t3_16" L_t3_16 --loop "$LQ" --passes 3 --capacity 16384 --dump-layers 3,44,47,71 --tmax 128 "$l16"
gpu "L t3_16_1" L_t3_16_1 --loop "$LQ" --passes 3 --capacity 16384 --dump-layers 44,47,71 --tmax 1 "$l16"
gpu "L t3_16_171" L_t3_16_171 --loop "$LQ" --passes 3 --capacity 16384 --dump-layers 44,47,71 --tmax 171 "$l16"
gpu "L t1_8" L_t1_8 --loop "$LQ" --passes 1 --capacity 8192 --dump-layers 39 --tmax 128 "$l8"
gpu "L t3_8" L_t3_8 --loop "$LQ" --passes 3 --capacity 8192 --dump-layers 71 --tmax 128 "$l8"
g ref
nice -n 19 timeout 10800 "$F" qwen4-ref "$M" "$Q/ref47" --layer 15 --input "$Q/L_t3_16.L47.in.f32" "$l16" > "$Q/ref47.log" 2>&1; c=$?
log "ref47 rc=$c: $(tail -1 "$Q/ref47.log")"; [ $c = 0 ] || rcs=1
g runs
# The verdict is the strict check's alone; the raw files go only after it says PASS and its receipt is on disk.
"$PY" -I "$CK" "$Q" --oracle "$O" --r00q "$B" --ref "$RD" --rcs "$rcs" --out "$Q/r01.json" > "$Q/r01.out" 2>&1; cc=$?
V=$(tail -1 "$Q/r01.out"); { [ "$cc" = 0 ] && [ "$V" = PASS ]; } || V=FAIL
sync
log "R01 strict check rc=$cc: $V"
if [ "$V" = PASS ] && [ -s "$Q/r01.json" ]; then
  rm -f "$Q"/L_*.f32 "$Q"/L_*.u32 "$Q"/ref47.layer.f32 "$Q"/ref47.kept.u32 "$Q"/S_p?_b.*.f32 "$Q"/S_p?_t1.*.f32
  O2="$LAB/runs/q4/lqgpu_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O2" && mv "$Q"/S_p?_t2.* "$Q"/S_p?_t3.* "$O2"/ && cp "$Q/r01.json" "$O2"/
  log "long dumps, ref47 and the b / t1 f32 deleted (sha256 in r01.json); GPU T2 / T3 kept in $O2"
else
  log "all files kept (strict check $V)"
fi
g after
log "RESULT LQ-R01 fixed-T GPU loop verdict $V"
log "QUEUE_DONE"
