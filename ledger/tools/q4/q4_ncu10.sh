#!/usr/bin/env bash
# Q4-21 ncu10 (v3.0.398, exploration only, no verdict): kernel-level breakdown of the deployed prefill at 200K, the start of the
# kernel-level phase (v3.0.397). Binary astral-q4-f777211e (fork 23), the deployment kernel env (H18 + ARENA + PF_NL0 + Swift
# overlay); the CLI path (qwen4-spec, no draft), so only prefill kernels.
#   1. nsys CUDA trace (no counters) of the plain 204,800 prefill (doc_204800.ids): per-kernel time share.
#   2. ncu (sudo -n, user-installed rule) on the top 8 kernels of step 1, late in the prefill (64 matching launches after the
#      first 60,000 launches of any kernel): SpeedOfLight, warp states, occupancy, memory and instruction sections.
# usage (from $LAB): (setsid bash scratch/q4_ncu10.sh <package commit> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/ncu10"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; F="$LAB/runs/q4/bin/astral-q4-f777211e"; QG="$LAB/runs/queue_20261207g"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
[ -x "$F" ] || { echo "no binary $F" >&2; exit 1; }
[ -s "$QG/doc_204800.ids" ] || { echo "no doc_204800.ids" >&2; exit 1; }
log "package $PC; F $(sha256sum "$F" | cut -c1-16)"
export CUDA_MODULE_LOADING=EAGER
for v in $(compgen -v ASTRAL_); do unset "$v"; done
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
HK="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_EXPERTS_GGUF=$IQ ASTRAL_Q4_DENSE_MMA=f16 ASTRAL_Q8_WARP_ROWS=4 ASTRAL_Q4_AHEAD=16 ASTRAL_Q4_AHEAD_V=0 ASTRAL_Q4_FAST_SMALL=1 ASTRAL_Q4_AHEAD_UP=1 ASTRAL_Q4_GRAPH=2"
H8="$HK ASTRAL_Q4_TMAX=2048 ASTRAL_Q4_ATTN_MMA=1 ASTRAL_Q4_HC_MMA=1 ASTRAL_Q4_P1_ROUTER=1 ASTRAL_Q4_IDX_MMA=1 ASTRAL_GDN_R8=1 ASTRAL_Q4_GEMM_L=1 ASTRAL_Q4_MOE_NOREP=1 ASTRAL_Q4_HC_FUSE=1"
H9="$H8 ASTRAL_Q4_BF16_L=1 ASTRAL_Q4_HC_IRMS=1 ASTRAL_Q4_PF_OVERLAP=1"
H10="$H9 ASTRAL_Q4_DENSE_S8=1 ASTRAL_Q4_IQ_S8=1 ASTRAL_Q4_TOPK2=1 ASTRAL_Q4_IQ_T128=1"
H11="$H10 ASTRAL_Q4_BF16_M=1 ASTRAL_Q4_ATTN_NS=4 ASTRAL_Q4_SWQ8=1"
H12="$H11 ASTRAL_Q4_SCRATCH_ALIAS=1 ASTRAL_Q4_TMAX=4096"
H13="$H12 ASTRAL_Q4_IQ_RAW=1 ASTRAL_Q4_S8_SC=1 ASTRAL_GDN_R8V=1 ASTRAL_Q4_ATTN_KV1=1 ASTRAL_Q4_HC_MIX2=1 ASTRAL_Q4_HC_LAZY=1 ASTRAL_Q4_IQ_W8=1 ASTRAL_Q4_PREQ=1 ASTRAL_Q4_IQ_SWQ=1"
H14="$H13 ASTRAL_Q4_COMB_INJ=1 ASTRAL_Q4_QX_SHARE=1 ASTRAL_Q4_MIX_Q=1 ASTRAL_Q4_S8_LW=1 ASTRAL_Q4_IDX_G=1 ASTRAL_Q4_TOPK3=1"
H15="$H14 ASTRAL_Q4_IQ_LB=1"
H16="$H15 ASTRAL_Q4_ATTN_VT=3"
H17="$H16 ASTRAL_GDN_R8U=4"; H18="$H17 ASTRAL_Q4_BF16_MW=1"
SD="ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_DRAFT_FLOOR=0.35"
OV="$MODELS/qwen4/swift-attn-overlay@b4be5d4"
H17="$H16 ASTRAL_GDN_R8U=4"; H18="$H17 ASTRAL_Q4_BF16_MW=1"
[ -d "$OV" ] || { log "no overlay $OV"; exit 1; }
E="$H18 ASTRAL_Q4_ARENA=1 ASTRAL_Q4_PF_NL0=1 ASTRAL_Q4_OVERLAY=$OV"
NS=/usr/local/bin/nsys; NC=/usr/local/cuda-12.3/bin/ncu
g before
used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB used)"; exit 1; }
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" "$OV"/* > /dev/null 2>&1; log "page cache: read in $(( $(date +%s) - t0 )) s"
env $E timeout 3600 nice "$NS" profile -t cuda --cuda-graph-trace=node -f true -o "$Q/pf" "$F" qwen4-spec "$M" none "$Q/P_nsys" --n 4 --capacity 206848 --tmax 4096 @"$QG/doc_204800.ids" > "$Q/nsys.log" 2>&1
log "nsys rc=$?: $(grep -E "^qwen4-spec" "$Q/nsys.log" | tail -1 | cut -c1-200)"
"$NS" stats --report cuda_gpu_kern_sum --format csv -o "$Q/kern" "$Q/pf.nsys-rep" > "$Q/nsys_stats.log" 2>&1; log "nsys stats rc=$?"
g nsys
TOP=$(python3 -IB - "$Q/kern_cuda_gpu_kern_sum.csv" <<'PY'
import csv, re, sys
rows = list(csv.DictReader(open(sys.argv[1])))
tot = sum(float(r["Total Time (ns)"]) for r in rows)
agg = {}
for r in rows:
    n = re.match(r"\s*(?:void\s+)?([A-Za-z_][A-Za-z0-9_:]*)", r["Name"]).group(1).split("::")[-1]
    a = agg.setdefault(n, [0.0, 0])
    a[0] += float(r["Total Time (ns)"]); a[1] += int(r["Instances"])
top = sorted(agg.items(), key=lambda kv: -kv[1][0])
with open(sys.argv[1].replace("kern_cuda_gpu_kern_sum.csv", "kern_top.txt"), "w") as f:
    f.write("kernels total %.0f ms\n" % (tot / 1e6))
    for n, (t, c) in top[:30]:
        f.write("%5.1f%% %8.1f ms %7d x %8.1f us  %s\n" % (100 * t / tot, t / 1e6, c, t / c / 1e3, n))
print("|".join(n for n, _ in top[:8]))
PY
)
log "top8: $TOP"
[ -n "$TOP" ] || { log "no kernel list"; exit 1; }
rm -f "$Q/pf.sqlite"
used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB used)"; exit 1; }
MET=lts__t_tag_requests.avg.pct_of_peak_sustained_elapsed,lts__t_sectors.avg.pct_of_peak_sustained_elapsed,dram__throughput.avg.pct_of_peak_sustained_elapsed,smsp__issue_active.avg.pct_of_peak_sustained_active,sm__pipe_tensor_op_imma_cycles_active.avg.pct_of_peak_sustained_active,sm__pipe_tensor_op_hmma_cycles_active.avg.pct_of_peak_sustained_active,sm__warps_active.avg.pct_of_peak_sustained_active,l1tex__throughput.avg.pct_of_peak_sustained_active,lts__t_sector_hit_rate.pct,gpu__compute_memory_throughput.avg.pct_of_peak_sustained_elapsed,sm__throughput.avg.pct_of_peak_sustained_elapsed
sudo -n "$NC" --section SpeedOfLight --section WarpStateStats --section Occupancy --section SchedulerStats --section MemoryWorkloadAnalysis --section LaunchStats --section InstructionStats --section ComputeWorkloadAnalysis --metrics "$MET" \
  --import-source no -f -o "$Q/top" -k "regex:$TOP" --launch-skip-before-match 60000 --launch-count 64 \
  env $E timeout 5400 "$F" qwen4-spec "$M" none "$Q/P_ncu" --n 4 --capacity 206848 --tmax 4096 @"$QG/doc_204800.ids" > "$Q/ncu.log" 2>&1
log "ncu rc=$?: $(grep -E "^qwen4-spec|==ERROR==|==WARNING==" "$Q/ncu.log" | tail -2 | cut -c1-200 | tr "\n" " ")"
g ncu
"$NC" --import "$Q/top.ncu-rep" --page raw --csv --metrics "gpu__time_duration.sum,launch__registers_per_thread,launch__occupancy_limit_registers,launch__occupancy_limit_shared_mem,launch__grid_size,launch__block_size,$MET" > "$Q/raw.csv" 2> "$Q/raw.err"; log "ncu raw rc=$? $(wc -l < "$Q/raw.csv") lines"
"$NC" --import "$Q/top.ncu-rep" --page details --print-details all > "$Q/details.txt" 2>&1; log "ncu details rc=$? $(wc -c < "$Q/details.txt") bytes"
rm -f "$Q/top.ncu-rep"
g after
log "NCU10_DONE"
