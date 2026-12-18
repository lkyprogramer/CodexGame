#!/usr/bin/env bash
# L4 ncu11 (v3.0.432, exploration only, no verdict): where the indexer's time goes late in the 204,800 plain prefill after window 29
# (TOPK4 -0.3 s, IDX_MMA3 no gain). Fork d2d7782, production v3.0.431 configuration:
#   T4  + ASTRAL_Q4_TOPK4=1: astral_q4_idx_topk4 and astral_q4_idx_score_mma;   T3  as is: astral_q4_idx_topk3.
# 3 launches of each kernel after the first 70,000 launches of any kernel; sections incl. WarpStateStats, SourceCounters (SASS).
# Production is stopped for the window and started at the end; the driver guard runs before and after every GPU step.
# usage (from $LAB): (setsid bash scratch/q4_l4_ncu11.sh <package commit> <binary> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/l4_ncu11"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; F="$LAB/runs/q4/bin/${2:?binary}"; BASE=HY; QG="$LAB/runs/queue_20261207g"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
OV="$MODELS/qwen4/swift-attn-overlay@b4be5d4"
PROD=openclaw-qwen38-next.service
NC=/usr/local/cuda-12.3/bin/ncu
cd "$LAB" || exit 1
[ -x "$F" ] && [ -d "$OV" ] || { log "missing binary or overlay"; exit 1; }
log "package $PC; F $(sha256sum "$F" | cut -c1-16); base $BASE"
export CUDA_MODULE_LOADING=EAGER
for v in $(compgen -v ASTRAL_); do unset "$v"; done
GUARD_BAD=0
finish() {
  if [ "$GUARD_BAD" = 0 ]; then sudo -n /usr/bin/systemctl start "$PROD"; log "prod start rc=$? ($(systemctl is-active "$PROD"))"
  else log "guard failed: production left stopped"; fi
}
g() { guard > "$Q/guard_$1.txt" 2>&1 || { GUARD_BAD=1; log "guard rc=3 at $1"; exit 3; }; }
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
E="CUDA_MODULE_LOADING=EAGER $H18 ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_DRAFT_FLOOR=0.35 ASTRAL_Q4_PF_NL0=1 ASTRAL_Q4_OVERLAY=$OV ASTRAL_GDN_R8U=5 ASTRAL_Q4_HC_MIX64=1"
cp "$LAB/runs/q4/l0_w1/doc_204800.ids" "$LAB/scratch/vocab_freq64k.txt" "$Q/" || exit 1
cfg() { local c="ASTRAL_Q4_IQ_MRX=1 ASTRAL_Q4_TOPK_SEG=1 ASTRAL_Q4_DRAFT_ATTN2=1 ASTRAL_Q4_DRAFT_VOCAB=$Q/vocab_freq64k.txt ASTRAL_Q4_PAR=1 ASTRAL_Q4_IQ_DQ=1"; c="$c ASTRAL_Q4_ROUTER_FUSE=2 ASTRAL_Q4_AHEAD_V=16 ASTRAL_Q4_AHEAD_VMAX=3"; c="$c ASTRAL_Q4_HEAD=hybrid ASTRAL_Q4_PF_F16S=1"; case $1 in T3) echo "$c";; T4) echo "$c ASTRAL_Q4_TOPK4=1";; esac; }
g before
trap finish EXIT
sudo -n /usr/bin/systemctl stop "$PROD"; log "prod stop rc=$?"
for i in $(seq 90); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB used)"; exit 1; }
SECT="--section SpeedOfLight --section WarpStateStats --section Occupancy --section SchedulerStats --section MemoryWorkloadAnalysis --section LaunchStats --section InstructionStats --section ComputeWorkloadAnalysis --section SourceCounters"
MET="gpu__time_duration.sum,lts__t_sectors.avg.pct_of_peak_sustained_elapsed,dram__throughput.avg.pct_of_peak_sustained_elapsed,smsp__issue_active.avg.pct_of_peak_sustained_active,sm__pipe_tensor_op_hmma_cycles_active.avg.pct_of_peak_sustained_active,sm__warps_active.avg.pct_of_peak_sustained_active,l1tex__data_pipe_lsu_wavefronts_mem_shared.sum,smsp__inst_executed.sum"
for k in T4 T3; do
  case $k in T4) re="regex:idx_topk4|idx_score_mma$";; T3) re="regex:idx_topk3";; esac
  sudo -n "$NC" --clock-control none --cache-control none $SECT --metrics "$MET" --import-source no -f -o "$Q/$k" -k "$re" --launch-skip-before-match 70000 --launch-count 6 \
    env $E $(cfg $k) timeout 3600 "$F" qwen4-spec "$M" none "$Q/P_$k" --n 4 --capacity 206848 --tmax 4096 @"$Q/doc_204800.ids" > "$Q/ncu_$k.log" 2>&1
  log "$k ncu rc=$?: $(grep -E '^qwen4-spec|==ERROR==' "$Q/ncu_$k.log" | tail -2 | cut -c1-200 | tr '\n' ' ')"
  g "$k"
  "$NC" --import "$Q/$k.ncu-rep" --page raw --csv --metrics "$MET" > "$Q/raw_$k.csv" 2> "$Q/raw_$k.err"
  "$NC" --import "$Q/$k.ncu-rep" --page details --print-details all > "$Q/details_$k.txt" 2>&1
  "$NC" --import "$Q/$k.ncu-rep" --page source --csv --print-source sass > "$Q/sass_$k.csv" 2> "$Q/sass_$k.err"
  log "$k exports: raw $(wc -l < "$Q/raw_$k.csv") details $(wc -l < "$Q/details_$k.txt") sass $(wc -l < "$Q/sass_$k.csv") lines"
done
g after
log "L4_NCU11_DONE"
