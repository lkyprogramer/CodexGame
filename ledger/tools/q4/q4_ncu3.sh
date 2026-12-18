#!/usr/bin/env bash
# Q4-21 ncu3 (exploration only, no verdict): is the dense int8 GEMM astral_gemm_q8_0_s8_lc (21.5% of prefill, nsys4) still bound by
# L2 tag requests as s8_l was in ncu1 (L2 T Tag Requests 92%, one sector per request)? ncu --set full on 4 launches of it from the
# second 4096-token launch. Binary F = astral-q4-8e17b893; h13b + COMB_INJ + QX_SHARE + MIX_Q; plain doc_32768.
# usage (from $LAB): (setsid bash scratch/q4_ncu3.sh <package commit> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/ncu3"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; F="$LAB/runs/q4/bin/astral-q4-8e17b893"; QG="$LAB/runs/queue_20261207g"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
log "package $PC; F $(sha256sum "$F" | cut -c1-16)"
export CUDA_MODULE_LOADING=EAGER
for v in $(compgen -v ASTRAL_); do unset "$v"; done
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
HK="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_EXPERTS_GGUF=$IQ ASTRAL_Q4_DENSE_MMA=f16 ASTRAL_Q8_WARP_ROWS=4 ASTRAL_Q4_AHEAD=16 ASTRAL_Q4_AHEAD_V=0 ASTRAL_Q4_FAST_SMALL=1 ASTRAL_Q4_AHEAD_UP=1 ASTRAL_Q4_GRAPH=2"
H8="$HK ASTRAL_Q4_ATTN_MMA=1 ASTRAL_Q4_HC_MMA=1 ASTRAL_Q4_P1_ROUTER=1 ASTRAL_Q4_IDX_MMA=1 ASTRAL_GDN_R8=1 ASTRAL_Q4_GEMM_L=1 ASTRAL_Q4_MOE_NOREP=1 ASTRAL_Q4_HC_FUSE=1"
H11="$H8 ASTRAL_Q4_BF16_L=1 ASTRAL_Q4_HC_IRMS=1 ASTRAL_Q4_PF_OVERLAP=1 ASTRAL_Q4_DENSE_S8=1 ASTRAL_Q4_IQ_S8=1 ASTRAL_Q4_TOPK2=1 ASTRAL_Q4_IQ_T128=1 ASTRAL_Q4_BF16_M=1 ASTRAL_Q4_ATTN_NS=4 ASTRAL_Q4_SWQ8=1"
E="$H11 ASTRAL_Q4_SCRATCH_ALIAS=1 ASTRAL_Q4_TMAX=4096 ASTRAL_Q4_IQ_RAW=1 ASTRAL_Q4_S8_SC=1 ASTRAL_GDN_R8V=1 ASTRAL_Q4_ATTN_KV1=1 ASTRAL_Q4_HC_MIX2=1 ASTRAL_Q4_HC_LAZY=1 ASTRAL_Q4_IQ_W8=1 ASTRAL_Q4_PREQ=1 ASTRAL_Q4_IQ_SWQ=1 ASTRAL_Q4_COMB_INJ=1 ASTRAL_Q4_QX_SHARE=1 ASTRAL_Q4_MIX_Q=1"
NC=/usr/local/cuda-12.3/bin/ncu
g before
used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB used)"; exit 1; }
sudo -n "$NC" --set full --import-source no -f -o "$Q/lc" -k regex:astral_gemm_q8_0_s8_lc --launch-skip 200 --launch-count 4 \
  env $E timeout 3600 "$F" qwen4-spec "$M" none "$Q/P_ncu" --n 4 --capacity 34816 --tmax 4096 @"$QG/doc_32768.ids" > "$Q/ncu.log" 2>&1
log "ncu rc=$?: $(grep -E '^qwen4-spec|==ERROR==|==WARNING==' "$Q/ncu.log" | tail -2 | cut -c1-200 | tr '\n' ' ')"
g ncu
"$NC" --import "$Q/lc.ncu-rep" --page details --print-details all > "$Q/details.txt" 2>&1; log "ncu details rc=$? $(wc -c < "$Q/details.txt") bytes"
g after
log "NCU3_DONE"
