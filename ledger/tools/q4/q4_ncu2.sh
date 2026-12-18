#!/usr/bin/env bash
# Q4-21 step 42 profile (no verdict): h12b + the six bitwise opt-ins of v3.0.300 - 303 (IQ_RAW, S8_SC, GDN_R8V, ATTN_KV1, HC_MIX2,
# HC_LAZY), plain doc 32,768 prefill; the same steps as q4_ncu1.sh, to re-rank the bottlenecks.
#   1. nsys CUDA trace (no counters): per-kernel time share of the whole prefill.
#   2. ncu --set full (sudo -n, user-installed rule for /usr/local/cuda-12.3/bin/ncu): 160 kernel launches from the second
#      4096-token launch (mid context), so every kernel of a GDN and a QSA layer is covered.
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/ncu2"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?fork commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; E7="$LAB/runs/queue_20261207e"; QG="$LAB/runs/queue_20261207g"; PY="$LAB/venv/bin/python"
CORPUS="$LAB/runs/t17/inputs/corpus.txt"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
log "package $PC; F $FC"
[ -x "$F" ] || { log "no binary $F"; exit 1; }
grep -E "/(e1\.jobs|lb|lb200)\.jsonl$" "$E7/inputs.sha256" | sha256sum -c --quiet - || { log "M2a jobs changed"; exit 1; }
log "binary $(sha256sum "$F" | cut -c1-16); IQ $(stat -c %s "$IQ") bytes"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" "$D"/*.safetensors > /dev/null; log "page cache: read in $(( $(date +%s) - t0 )) s"
export CUDA_MODULE_LOADING=EAGER
for v in $(compgen -v ASTRAL_); do unset "$v"; done
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
HK="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_EXPERTS_GGUF=$IQ ASTRAL_Q4_DENSE_MMA=f16 ASTRAL_Q8_WARP_ROWS=4 ASTRAL_Q4_AHEAD=16 ASTRAL_Q4_AHEAD_V=0 ASTRAL_Q4_FAST_SMALL=1 ASTRAL_Q4_AHEAD_UP=1 ASTRAL_Q4_GRAPH=2"
H8="$HK ASTRAL_Q4_TMAX=2048 ASTRAL_Q4_ATTN_MMA=1 ASTRAL_Q4_HC_MMA=1 ASTRAL_Q4_P1_ROUTER=1 ASTRAL_Q4_IDX_MMA=1 ASTRAL_GDN_R8=1 ASTRAL_Q4_GEMM_L=1 ASTRAL_Q4_MOE_NOREP=1 ASTRAL_Q4_HC_FUSE=1"
H9="$H8 ASTRAL_Q4_BF16_L=1 ASTRAL_Q4_HC_IRMS=1 ASTRAL_Q4_PF_OVERLAP=1"
H10="$H9 ASTRAL_Q4_DENSE_S8=1 ASTRAL_Q4_IQ_S8=1 ASTRAL_Q4_TOPK2=1 ASTRAL_Q4_IQ_T128=1"
H11="$H10 ASTRAL_Q4_BF16_M=1 ASTRAL_Q4_ATTN_NS=4 ASTRAL_Q4_SWQ8=1"
NEW="ASTRAL_Q4_SCRATCH_ALIAS=1 ASTRAL_Q4_TMAX=4096"
SD="ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_DRAFT_FLOOR=0.35"
armenv() { case $1 in h11ad) echo "$H11 $SD" ;; h12ad) echo "$H11 $SD ASTRAL_Q4_SCRATCH_ALIAS=1 ASTRAL_Q4_TMAX=4096" ;; *) echo "" ;; esac; }
tm() { case $1 in h12*) echo 4096 ;; *) echo 2048 ;; esac; }
run() {  # tag, stem, arm, astral words...
  local tag=$1 stem=$2 a=$3 used S c; shift 3
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return; }
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  env $(armenv "$a") ASTRAL_SPEC_HASH=1 timeout 5400 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(grep -E '^qwen4-spec|^xm-score|cases passed|replay bitwise|rror' "$Q/$stem.log" | tail -1 | cut -c1-200)"
  g "$stem"
}
g before
E="$H11 ASTRAL_Q4_SCRATCH_ALIAS=1 ASTRAL_Q4_TMAX=4096 ASTRAL_Q4_IQ_RAW=1 ASTRAL_Q4_S8_SC=1 ASTRAL_GDN_R8V=1 ASTRAL_Q4_ATTN_KV1=1 ASTRAL_Q4_HC_MIX2=1 ASTRAL_Q4_HC_LAZY=1 ASTRAL_SPEC_HASH=1"
NS=/usr/local/bin/nsys; NC=/usr/local/cuda-12.3/bin/ncu
env $E timeout 1800 "$NS" profile -t cuda --cuda-graph-trace=node -f true -o "$Q/pf" "$F" qwen4-spec "$M" none "$Q/P_nsys" --n 8 --capacity 34816 --tmax 4096 @"$QG/doc_32768.ids" > "$Q/nsys.log" 2>&1
log "nsys rc=$?: $(grep -E '^qwen4-spec' "$Q/nsys.log" | tail -1 | cut -c1-160)"
"$NS" stats --report cuda_gpu_kern_sum --format csv -o "$Q/kern" "$Q/pf.nsys-rep" > "$Q/nsys_stats.log" 2>&1; log "nsys stats rc=$?"
g nsys
sudo -n "$NC" --set full --import-source no -f -o "$Q/pf32k" --launch-skip 600 --launch-count 160 \
  env $E CUDA_MODULE_LOADING=EAGER timeout 3600 "$F" qwen4-spec "$M" none "$Q/P_ncu" --n 4 --capacity 34816 --tmax 4096 @"$QG/doc_32768.ids" > "$Q/ncu.log" 2>&1
log "ncu rc=$?: $(grep -E '^qwen4-spec|==ERROR==|==WARNING==' "$Q/ncu.log" | tail -2 | cut -c1-200 | tr '\n' ' ')"
g ncu
"$NC" --import "$Q/pf32k.ncu-rep" --page raw --csv \
  --metrics gpu__time_duration.sum,sm__throughput.avg.pct_of_peak_sustained_elapsed,gpu__compute_memory_throughput.avg.pct_of_peak_sustained_elapsed,dram__throughput.avg.pct_of_peak_sustained_elapsed,lts__t_sector_hit_rate.pct,l1tex__throughput.avg.pct_of_peak_sustained_active,sm__pipe_tensor_op_hmma_cycles_active.avg.pct_of_peak_sustained_active,sm__inst_executed_pipe_tensor_op_imma.avg.pct_of_peak_sustained_active,sm__warps_active.avg.pct_of_peak_sustained_active,launch__registers_per_thread,launch__occupancy_limit_registers,launch__occupancy_limit_shared_mem,smsp__average_warp_latency_issue_stalled_long_scoreboard,smsp__average_warp_latency_issue_stalled_barrier,smsp__average_warp_latency_issue_stalled_math_pipe_throttle,smsp__average_warp_latency_issue_stalled_mio_throttle,smsp__average_warp_latency_issue_stalled_short_scoreboard,smsp__average_warp_latency_issue_stalled_wait,smsp__average_warp_latency_issue_stalled_not_selected,smsp__average_warp_latency_issue_stalled_lg_throttle,smsp__issue_active.avg.pct_of_peak_sustained_active,l1tex__data_bank_conflicts_pipe_lsu_mem_shared.sum \
  > "$Q/raw.csv" 2> "$Q/raw.err"; log "ncu raw rc=$? $(wc -l < "$Q/raw.csv") lines"
"$NC" --import "$Q/pf32k.ncu-rep" --page details --print-details all > "$Q/details.txt" 2>&1; log "ncu details rc=$? $(wc -c < "$Q/details.txt") bytes"
g after
log "PROFILE_DONE"
