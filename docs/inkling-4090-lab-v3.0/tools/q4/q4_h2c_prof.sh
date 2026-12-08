#!/usr/bin/env bash
# Q4-17Q H2c step 0 (exploration only, no verdict; v3.0.254): where H-S decode time goes. Binary F = astral-q4-9cc7ea35.
# Waits for q4_h3_gate.sh. Back to back, plain, tmax 1024, --n 128: R0 (ka) and H-S (ka + IQ3_S experts) at 65,536 and
# 204,800 (decode ms / step), then nsys (cuda trace) of each at 65,536 --n 128: kernel sums (decode dominates the kernel
# count; the prefill share is read from the same csv by kernel name).
# usage (from $LAB): (setsid bash scratch/q4_h2c_prof.sh <package commit> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/h2c_prof"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; F="$LAB/runs/q4/bin/astral-q4-9cc7ea35"; QG="$LAB/runs/queue_20261207g"; R="$LAB/runs/q4/q417f_smoke"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
log "package $PC; waiting for the H3 gate"
for _ in $(seq 1 960); do pgrep -f "scratch/q4_h3_gat[e].sh" > /dev/null || break; sleep 30; done
pgrep -f "scratch/q4_h3_gat[e].sh" > /dev/null && { log "the H3 gate is still running"; exit 1; }
grep -q "guard rc=3" "$LAB/runs/q4/h3_gate/STATUS" 2>/dev/null && { log "the H3 gate stopped on the guard"; exit 3; }
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX ASTRAL_Q4_PROFILE ASTRAL_Q4_DENSE_KEEP ASTRAL_Q4_ARENA ASTRAL_Q4_DRAFT ASTRAL_SPEC_LOG ASTRAL_SAMPLE ASTRAL_Q4_IDX_ROWS ASTRAL_Q4_SPARSE_G ASTRAL_GDN_TWOPASS ASTRAL_Q4_DENSE_MMA ASTRAL_Q4_PLE_READERS ASTRAL_Q4_EXPERTS_GGUF ASTRAL_Q4_IQ_MMA
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
K="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_ARENA=1"
run() {  # tag, stem, arm (ka | hs), nsys (0 | 1), astral words...
  local tag=$1 stem=$2 arm=$3 ns=$4 used S c e; shift 4
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return; }
  case $arm in ka) e="$K" ;; hs) e="$K ASTRAL_Q4_EXPERTS_GGUF=$IQ" ;; esac
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  if [ "$ns" = 1 ]; then
    env $e timeout 3600 nsys profile --trace=cuda --sample=none --cpuctxsw=none --force-overwrite true -o "$Q/$stem" "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
  else
    env $e timeout 3600 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
  fi
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(grep -E '^qwen4-spec|rror' "$Q/$stem.log" | tail -1 | cut -c1-200)"
  g "$stem"
}
g before
for n in 65536 204800; do
  ids="$R/doc_$n.ids"; [ $n = 204800 ] && ids="$QG/doc_204800.ids"
  for a in ka hs; do run "T $a $n" "T_${a}_$n" $a 0 qwen4-spec "$M" none "$Q/T_${a}_$n" --n 128 --capacity $((n + 2048)) --tmax 1024 @"$ids"; done
done
for a in ka hs; do run "P $a 65536" "P_$a" $a 1 qwen4-spec "$M" none "$Q/P_$a" --n 128 --capacity 67584 --tmax 1024 @"$R/doc_65536.ids"; done
g after
for a in ka hs; do nice -n 19 nsys stats --report cuda_gpu_kern_sum --format csv --output "$Q/kern_$a" "$Q/P_$a.nsys-rep" > "$Q/stats_$a.log" 2>&1; log "nsys stats $a rc=$?"; done
python3 -IB - "$Q" > "$Q/cmp.txt" 2>&1 <<'PY'
import csv, glob, json, os, sys
q = sys.argv[1]
for n in (65536, 204800):
    for a in ("ka", "hs"):
        try: j = json.load(open(os.path.join(q, "T_%s_%d.json" % (a, n))))
        except (OSError, ValueError): print("T", a, n, "MISSING"); continue
        p = j["plain"]; print("T", a, n, "prefill_s %.2f decode_ms %.3f" % (p["prefill_ms"] / 1e3, p["decode_ms"] / p["steps"]))
for a in ("ka", "hs"):
    f = glob.glob(os.path.join(q, "kern_%s*.csv" % a))
    if not f: print("kern", a, "MISSING"); continue
    rows = list(csv.DictReader(open(f[0])))
    tot = sum(float(r["Total Time (ns)"]) for r in rows)
    print("kern", a, "total_ms %.1f" % (tot / 1e6))
    for r in sorted(rows, key=lambda r: -float(r["Total Time (ns)"]))[:14]:
        print("   %-60s %9.1f ms %7s calls" % (r["Name"][:60], float(r["Total Time (ns)"]) / 1e6, r["Instances"]))
PY
log "cmp: $(grep -c . "$Q/cmp.txt") lines"
log "PROF_DONE"
