#!/usr/bin/env bash
# Q4-17Q H2c kernel A/B (exploration only, no verdict; v3.0.256): nsys (cuda trace) per-kernel averages of the IQ decode /
# verify kernels for binaries given as args (tag=path ...), H-S plain a1 --n 128 and H-S + DFlash2 S a3 --n 192; R0 (ka / kad) once
# with the first binary for the NVFP4 counterparts. usage: (setsid bash scratch/q4_h2c_kab.sh <out dir name> tag=bin ... > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/${1:?out}"; shift; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
QG="$LAB/runs/queue_20261207g"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
pgrep -f "scratch/q4_h2c2_smok[e].sh" > /dev/null && { log "the H2c smoke is still running"; exit 1; }
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX ASTRAL_Q4_PROFILE ASTRAL_Q4_DENSE_KEEP ASTRAL_Q4_ARENA ASTRAL_Q4_DRAFT ASTRAL_SPEC_LOG ASTRAL_SAMPLE ASTRAL_Q4_IDX_ROWS ASTRAL_Q4_SPARSE_G ASTRAL_GDN_TWOPASS ASTRAL_Q4_DENSE_MMA ASTRAL_Q4_PLE_READERS ASTRAL_Q4_EXPERTS_GGUF ASTRAL_Q4_IQ_MMA
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
K="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_ARENA=1"
prof() {  # stem, binary, env, astral words...
  local stem=$1 bin=$2 e=$3 used c; shift 3
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$stem rc=98: GPU busy ($used MiB used)"; return; }
  env $e timeout 1800 nsys profile --trace=cuda --sample=none --cpuctxsw=none --force-overwrite true -o "$Q/$stem" "$bin" "$@" > "$Q/$stem.log" 2>&1; c=$?
  log "$stem rc=$c: $(grep -E '^qwen4-spec|rror' "$Q/$stem.log" | tail -1 | cut -c1-160)"
  g "$stem"
  nice -n 19 nsys stats --report cuda_gpu_kern_sum --format csv --output "$Q/kern_$stem" "$Q/$stem.nsys-rep" > /dev/null 2>&1
  rm -f "$Q/$stem.nsys-rep" "$Q/$stem.sqlite"
}
g before
first=""
for tb in "$@"; do t=${tb%%=*}; b=${tb#*=}; [ -n "$first" ] || first=$b
  prof "P_$t" "$b" "$K ASTRAL_Q4_EXPERTS_GGUF=$IQ" qwen4-spec "$M" none "$Q/P_$t" --n 128 @"$QG/a1.ids"
  prof "S_$t" "$b" "$K ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_EXPERTS_GGUF=$IQ" qwen4-spec "$M" "$D" "$Q/S_$t" --n 192 @"$QG/a3.ids"
done
prof P_r0 "$first" "$K" qwen4-spec "$M" none "$Q/P_r0" --n 128 @"$QG/a1.ids"
prof S_r0 "$first" "$K ASTRAL_Q4_DRAFT=q8" qwen4-spec "$M" "$D" "$Q/S_r0" --n 192 @"$QG/a3.ids"
g after
python3 -IB - "$Q" > "$Q/cmp.txt" 2>&1 <<'PY'
import csv, glob, os, sys
q = sys.argv[1]
for f in sorted(glob.glob(os.path.join(q, "kern_*.csv"))):
    rows = list(csv.DictReader(open(f)))
    tot = sum(float(r["Total Time (ns)"]) for r in rows)
    print("==", os.path.basename(f), "total_ms %.1f" % (tot / 1e6))
    for r in sorted(rows, key=lambda r: -float(r["Total Time (ns)"]))[:16]:
        print("   %-46s %8.1f ms %7s calls avg %7.1f us" % (r["Name"][:46], float(r["Total Time (ns)"]) / 1e6, r["Instances"], float(r["Avg (ns)"]) / 1e3))
PY
log "KAB_DONE"
