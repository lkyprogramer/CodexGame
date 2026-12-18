#!/usr/bin/env bash
# Queue 2026-12-10v (v3.0.309): LQ-V22a, the v2.2 adapter (HF sliderforthewin/Looped-Qwen4-35B-A3B @ 1574631b, released in bdabe89e;
# ckpt_best.safetensors sha256 c1c81ce7..., zero-LoRA, 46 tensors) on our loop (contract: docs/07_tasks.md, LQ-V22a, v3.0.309).
# F = fork $2 (qwen4-loop-ref, qwen4-gpu, qwen4-prof). Nothing here changes a default; the loop stays off the serve path.
#   D  download ckpt_best.json / .safetensors into $LAB/dl_lq_v22 (huggingface.co, else hf-mirror.com) and check both sha256
#   C  the v2.2 CPU oracle, qwen4-loop-ref --passes 2 / 3 on Q4-08 p1..p3 (as R00), and n3 = --passes 3 --s-hat mul_ref_rms
#      (the authors' vLLM entry hard-codes ns * rms(a); the checkpoint says rms_match)
#   S  qwen4-gpu as R01's short part: b (trunk), t1 / t2 / t3 (--loop v2.2), capacity 8192, --teacher, --generate 32
#   P  cost, reported only: qwen4-prof on the first 32,768 ids of doc_32768, trunk / T1 / T3 (launches of 128, not the H-S path)
# The verdict is lq_v22a_check.py's alone (R01's short-part gates S0 - S5 for v2.2, plus the s_hat and cost reports); its receipt
# v22a.json is written (tmp, fsync, rename) before anything is deleted; after a PASS the f32 / f64 go (sha256 in v22a.json).
# usage (from $LAB): (setsid bash scratch/queue_20261210v.sh <package commit> <F commit, full> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261210v"; [ -e "$Q" ] && { echo "queue dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
B0="$LAB/runs/queue_20261206b"; RD="$LAB/runs/q4/refd_20261204T222613Z"; QG="$LAB/runs/queue_20261207g"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; LQ="$LAB/dl_lq_v22"; O="$Q/oracle"
PY="$LAB/venv-convert/bin/python"; CK="$LAB/scratch/lq_v22a_check.py"
REV=1574631bdf25566d969a65292cc41234da4228c8
SHA_T=c1c81ce74de1d82389cdc172cbd4ff01404f2877853b45532389dcbdbb0f54cc; SHA_J=9eb222e64ec11f3c52f11962a92b28f6b812ffbcda0e265eb9c8c91c91082ab7
for x in "$F" "$PY"; do [ -x "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }; done
for x in "$CK" "$LAB/scratch/lq_r01_check.py" "$LAB/scratch/q4_kept.py" "$B0/p1_t1.json" "$RD/p1.ids" "$RD/p1.logits.f32" "$QG/doc_32768.ids"; do
  [ -s "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }
done
free=$(df -BG --output=avail "$Q" | tail -1 | tr -dc 0-9)
[ "$free" -ge 20 ] || { log "only $free GiB free"; log "RESULT not run"; exit 1; }
log "package $PC; F $FC $(sha256sum "$F" | cut -c1-16); checker $(sha256sum "$CK" | cut -c1-16)"
mkdir -p "$LQ" "$O"
for f in ckpt_best.json ckpt_best.safetensors; do
  [ -s "$LQ/$f" ] || curl -sfL -m 600 -o "$LQ/$f" "https://huggingface.co/sliderforthewin/Looped-Qwen4-35B-A3B/resolve/$REV/$f" \
    || curl -sfL -m 600 -o "$LQ/$f" "https://hf-mirror.com/sliderforthewin/Looped-Qwen4-35B-A3B/resolve/$REV/$f"
done
[ "$(sha256sum "$LQ/ckpt_best.safetensors" | cut -d' ' -f1)" = "$SHA_T" ] && [ "$(sha256sum "$LQ/ckpt_best.json" | cut -d' ' -f1)" = "$SHA_J" ] \
  || { log "D adapter sha256 mismatch"; log "RESULT not run"; exit 1; }
log "D adapter v2.2 sha256 ok"
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
cd "$LAB" || exit 1
g before
rcs=0
crun() {  # tag, out path, words after <dir> <loop dir> <out> of qwen4-loop-ref
  local tag=$1 out=$2 c; shift 2
  nice -n 10 timeout 3600 "$F" qwen4-loop-ref "$M" "$LQ" "$out" "$@" > "$out.log" 2>&1; c=$?
  log "$tag rc=$c: $(tail -1 "$out.log")"
  [ $c = 0 ] || rcs=1
}
run() {  # tag, file stem, subcommand, words after <dir> <out>
  local tag=$1 stem=$2 sc=$3 used S c; shift 3
  g "$stem.0"
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  if [ "$used" -ge 1024 ]; then log "$tag rc=98: GPU busy ($used MiB used)"; rcs=1; return; fi
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  timeout 3600 "$F" "$sc" "$M" "$Q/$stem" "$@" > "$Q/$stem.log" 2>&1; c=$?
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(tail -1 "$Q/$stem.log")"
  [ $c = 0 ] || rcs=1
  g "$stem.1"
}
for p in p1 p2 p3; do
  crun "C $p t2" "$O/${p}_t2" --passes 2 @"$RD/$p.ids"
  crun "C $p t3" "$O/${p}_t3" --passes 3 @"$RD/$p.ids"
  crun "C $p n3" "$O/${p}_n3" --passes 3 --s-hat mul_ref_rms @"$RD/$p.ids"
done
for p in p1 p2 p3; do
  ids="@$RD/$p.ids"
  run "S $p b" "S_${p}_b" qwen4-gpu --teacher "$RD/$p" --generate 32 "$ids"
  run "S $p t1" "S_${p}_t1" qwen4-gpu --loop "$LQ" --passes 1 --teacher "$RD/$p" --generate 32 "$ids"
  run "S $p t2" "S_${p}_t2" qwen4-gpu --loop "$LQ" --passes 2 --teacher "$O/${p}_t2" --generate 32 "$ids"
  run "S $p t3" "S_${p}_t3" qwen4-gpu --loop "$LQ" --passes 3 --teacher "$O/${p}_t3" --generate 32 "$ids"
done
run "P trunk" P_b qwen4-prof --capacity 32768 --decode 32 --reps 1 @"$QG/doc_32768.ids"
run "P t1" P_t1 qwen4-prof --capacity 32768 --decode 32 --reps 1 --loop "$LQ" --passes 1 @"$QG/doc_32768.ids"
run "P t3" P_t3 qwen4-prof --capacity 32768 --decode 32 --reps 1 --loop "$LQ" --passes 3 @"$QG/doc_32768.ids"
g gpu_done
nice -n 10 "$PY" -I "$CK" "$Q" --oracle "$O" --r00q "$B0" --ref "$RD" --rcs "$rcs" --out "$Q/v22a.json" > "$Q/v22a.out" 2>&1; cc=$?
V=$(tail -1 "$Q/v22a.out"); { [ "$cc" = 0 ] && [ "$V" = PASS ]; } || V=FAIL
sync
log "V22a strict check rc=$cc: $V"
if [ "$V" = PASS ] && [ -s "$Q/v22a.json" ]; then
  rm -f "$Q"/*.f32 "$Q"/*.f64 "$O"/*.layers.f32
  log "f32 / f64 deleted (sha256 in v22a.json; the oracle logits kept)"
else
  log "all files kept (strict check $V)"
fi
g after
log "RESULT LQ-V22a v2.2 adapter verdict $V"
log "QUEUE_DONE"
