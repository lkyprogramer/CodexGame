#!/usr/bin/env bash
# Q4-21 nsys3 (exploration only, no verdict; v3.0.312): where h13b + COMB_INJ prefill time goes after P7. Binary F = astral-q4-e8c6b45a.
# Plain doc_32768 --n 8, tmax 4096: one timing run without a profiler, then nsys (cuda trace) of the same run. Reports: kernel sums
# (cuda_gpu_kern_sum), and nsys_gaps.py over the prefill window (device idle time, the gaps >= 200 us, host-to-device copies: the
# PLE rows' synchronous upload of session.rs upload(), loopedqwen review v3.0.308).
# usage (from $LAB): (setsid bash scratch/q4_nsys3.sh <package commit> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/nsys3"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; F="$LAB/runs/q4/bin/astral-q4-e8c6b45a"; QG="$LAB/runs/queue_20261207g"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
log "package $PC; F $(sha256sum "$F" | cut -c1-16)"
for _ in $(seq 1 240); do pgrep -f "scratch/queue_20261210[v].sh" > /dev/null || break; sleep 30; done
pgrep -f "scratch/queue_20261210[v].sh" > /dev/null && { log "LQ-V22a is still running"; exit 1; }
export CUDA_MODULE_LOADING=EAGER
for v in $(compgen -v ASTRAL_); do unset "$v"; done
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
HK="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_EXPERTS_GGUF=$IQ ASTRAL_Q4_DENSE_MMA=f16 ASTRAL_Q8_WARP_ROWS=4 ASTRAL_Q4_AHEAD=16 ASTRAL_Q4_AHEAD_V=0 ASTRAL_Q4_FAST_SMALL=1 ASTRAL_Q4_AHEAD_UP=1 ASTRAL_Q4_GRAPH=2"
H8="$HK ASTRAL_Q4_ATTN_MMA=1 ASTRAL_Q4_HC_MMA=1 ASTRAL_Q4_P1_ROUTER=1 ASTRAL_Q4_IDX_MMA=1 ASTRAL_GDN_R8=1 ASTRAL_Q4_GEMM_L=1 ASTRAL_Q4_MOE_NOREP=1 ASTRAL_Q4_HC_FUSE=1"
H11="$H8 ASTRAL_Q4_BF16_L=1 ASTRAL_Q4_HC_IRMS=1 ASTRAL_Q4_PF_OVERLAP=1 ASTRAL_Q4_DENSE_S8=1 ASTRAL_Q4_IQ_S8=1 ASTRAL_Q4_TOPK2=1 ASTRAL_Q4_IQ_T128=1 ASTRAL_Q4_BF16_M=1 ASTRAL_Q4_ATTN_NS=4 ASTRAL_Q4_SWQ8=1"
H13="$H11 ASTRAL_Q4_SCRATCH_ALIAS=1 ASTRAL_Q4_TMAX=4096 ASTRAL_Q4_IQ_RAW=1 ASTRAL_Q4_S8_SC=1 ASTRAL_GDN_R8V=1 ASTRAL_Q4_ATTN_KV1=1 ASTRAL_Q4_HC_MIX2=1 ASTRAL_Q4_HC_LAZY=1 ASTRAL_Q4_IQ_W8=1 ASTRAL_Q4_PREQ=1 ASTRAL_Q4_IQ_SWQ=1 ASTRAL_Q4_COMB_INJ=1"
run() {  # tag, stem, nsys (0 | 1)
  local tag=$1 stem=$2 ns=$3 used c
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return; }
  if [ "$ns" = 1 ]; then
    env $H13 timeout 3600 nsys profile --trace=cuda --sample=none --cpuctxsw=none --force-overwrite true -o "$Q/$stem" "$F" qwen4-spec "$M" none "$Q/$stem" --n 8 --capacity 34816 --tmax 4096 @"$QG/doc_32768.ids" > "$Q/$stem.log" 2>&1; c=$?
  else
    env $H13 timeout 3600 "$F" qwen4-spec "$M" none "$Q/$stem" --n 8 --capacity 34816 --tmax 4096 @"$QG/doc_32768.ids" > "$Q/$stem.log" 2>&1; c=$?
  fi
  log "$tag rc=$c: $(grep -E '^qwen4-spec|rror' "$Q/$stem.log" | tail -1 | cut -c1-200)"
  g "$stem"
}
g before
run "T plain" T 0
run "P nsys" P 1
g after
nice -n 19 nsys stats --report cuda_gpu_kern_sum --format csv --output "$Q/kern" "$Q/P.nsys-rep" > "$Q/stats.log" 2>&1; log "nsys stats rc=$?"
nice -n 19 nsys export --type sqlite --force-overwrite true -o "$Q/P.sqlite" "$Q/P.nsys-rep" > "$Q/export.log" 2>&1; log "nsys export rc=$?"
nice -n 19 python3 -IB scratch/nsys_gaps.py "$Q/P.sqlite" 200 astral_q4_hc > "$Q/gaps.txt" 2>&1; log "gaps rc=$?"
python3 -IB - "$Q" > "$Q/kern.txt" 2>&1 <<'PY'
import csv, glob, os, sys
q = sys.argv[1]
f = glob.glob(os.path.join(q, "kern*.csv"))
rows = list(csv.DictReader(open(f[0]))) if f else []
tot = sum(float(r["Total Time (ns)"]) for r in rows)
print("total_ms %.1f" % (tot / 1e6))
for r in sorted(rows, key=lambda r: -float(r["Total Time (ns)"]))[:30]:
    print("  %-64s %9.1f ms %5.1f%% %7s calls" % (r["Name"][:64], float(r["Total Time (ns)"]) / 1e6, 100 * float(r["Total Time (ns)"]) / tot, r["Instances"]))
PY
rm -f "$Q/P.nsys-rep"
log "NSYS3_DONE"
