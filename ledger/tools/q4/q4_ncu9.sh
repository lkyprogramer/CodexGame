#!/usr/bin/env bash
# Q4-21 ncu9 (exploration only, no verdict): the decode GEMVs on h18b (stall reasons, DRAM / L2, occupancy) after nsys11 found the HC dz
# GEMV (astral_gemv_bf16, 33 blocks, 5.9 us x 80 a step) and the expert / LM head GEMVs leading plain decode. a1 prompt, --n 64; 80
# matching launches after the first 3,000 (decode). Binary F = astral-q4-9fac6103 (P12 deployment).
# usage (from $LAB): (setsid bash scratch/q4_ncu9.sh <package commit> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/ncu9"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; F="$LAB/runs/q4/bin/astral-q4-9fac6103"; QG="$LAB/runs/queue_20261207g"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
[ -x "$F" ] || { echo "no binary $F" >&2; exit 1; }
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
H17="$H16 ASTRAL_GDN_R8U=4"; NEW="ASTRAL_Q4_BF16_MW=1"
SD="ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_DRAFT_FLOOR=0.35"
E="$H16 ASTRAL_GDN_R8U=4 ASTRAL_Q4_BF16_MW=1"
NC=/usr/local/cuda-12.3/bin/ncu
g before
used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB used)"; exit 1; }
sudo -n "$NC" --section LaunchStats --section Occupancy --section SpeedOfLight --section ComputeWorkloadAnalysis --section MemoryWorkloadAnalysis \
  --section SchedulerStats --section WarpStateStats --section InstructionStats --import-source no -f -o "$Q/lw" -k "regex:astral_gemv_(bf16|q8_0|iq3_s)$|router_r8|argmax_rows|hc_mix_s4r256" --launch-skip 3000 --launch-count 80 \
  env $E timeout 3600 "$F" qwen4-spec "$M" none "$Q/P_ncu" --n 64 --capacity 34816 --tmax 4096 @"$QG/doc_32768.ids" > "$Q/ncu.log" 2>&1
log "ncu rc=$?: $(grep -E '^qwen4-spec|==ERROR==' "$Q/ncu.log" | tail -2 | cut -c1-200 | tr '\n' ' ')"
g ncu
"$NC" --import "$Q/lw.ncu-rep" --page details > "$Q/details.txt" 2> "$Q/details.err"; log "details rc=$? $(wc -l < "$Q/details.txt") lines"
"$NC" --import "$Q/lw.ncu-rep" --page raw --csv --metrics regex:smsp__average_warp.*_per_issue_active.ratio,gpu__time_duration.sum,launch__grid_size,smsp__inst_executed.sum,sm__pipe_tensor_op_imma_cycles_active.avg.pct_of_peak_sustained_active > "$Q/stall.csv" 2> "$Q/stall.err"; log "stall rc=$?"
rm -f "$Q/lw.ncu-rep"
g after
log "NCU9_DONE"
