#!/usr/bin/env bash
# Q4-21 step 66 probe (exploration only, no verdict): the P-gate G6 measurement (L 204,800 with the DFlash2 draft, spec, --n 64)
# on h17b + ASTRAL_Q4_BF16_MW=1 at --tmax 4096 / 6144 / 8192: free memory at the end (session ledger) and the whole-run minimum
# (24,564 MiB minus the nvidia-smi peak), and the prefill time. Binary astral-q4-a47e8932.
# usage (from $LAB): (setsid bash scratch/q4_s8ax_probe.sh <package commit> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/s8ax_probe"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; F="$LAB/runs/q4/bin/astral-q4-a47e8932"; QG="$LAB/runs/queue_20261207g"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
[ -x "$F" ] || { log "no binary $F"; exit 1; }
log "package $PC; F $(sha256sum "$F" | cut -c1-16)"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" "$D"/*.safetensors > /dev/null; log "page cache: read in $(( $(date +%s) - t0 )) s"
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
SD="ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_DRAFT_FLOOR=0.35"
E="$H16 ASTRAL_GDN_R8U=4 ASTRAL_Q4_BF16_MW=1 $SD ASTRAL_SPEC_HASH=1"
g before
for tm in 4096 6144 8192; do
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "L $tm rc=98: GPU busy ($used MiB used)"; continue; }
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/L_$tm.mem" 2>/dev/null &
  S=$!
  env $E timeout 3600 "$F" qwen4-spec "$M" "$D" "$Q/L_$tm" --n 64 --capacity 206848 --tmax $tm @"$QG/doc_204800.ids" > "$Q/L_$tm.log" 2>&1; c=$?
  kill $S 2>/dev/null; wait $S 2>/dev/null
  pk=$(sort -n "$Q/L_$tm.mem" | tail -1)
  fe=$(python3 -I -c 'import json,sys; j=json.load(open(sys.argv[1])); m={x["mark"]: x["used"] for x in j["memory"]["used"]}; print("%.1f" % ((j["memory"]["total"] - m["end"]) / 2**20), "prefill_ms", j["spec"]["prefill_ms"], "equal", j["spec"].get("equal_to_plain", "?"))' "$Q/L_$tm.json" 2>&1)
  log "L $tm rc=$c peak $pk MiB (whole-run min free $((24564 - pk)) MiB); free at end $fe"
  g "L_$tm"
done
g after
log "PROBE_DONE"
