#!/usr/bin/env bash
# L1 window 12 (v3.0.426): ASTRAL_Q4_ROUTER_FUSE=2 (fork 36cd8ea: the fused router picks its top k by two warp reductions on
# order-preserving keys instead of five shuffle rounds; A class, the same ids and weights). X1 = production (v3.0.425) +
# ASTRAL_Q4_ROUTER_FUSE=1 (window 10); X2 = production + ASTRAL_Q4_ROUTER_FUSE=2.
#   S   astral selftest (astral_q4_router_fused: =1 and =2 bit for bit the separate kernels, also with equal logits; everything else).
#   V   qwen4-prof on doc_8192 and doc_204800 (plain decode and verify widths); orders X1 X2 and X2 X1.
#   P   qwen4-spec --n 256 on doc_204800 and rs_8192, X1 and X2 (spec == plain; tokens and rounds equal between the arms).
#   D   ncu sections (SpeedOfLight, Occupancy, LaunchStats, WarpStateStats, SchedulerStats, MemoryWorkloadAnalysis, stall ratios)
#       on the largest kernels of doc_204800 verify_4 under X2, two launches per kernel and launch shape (--filter-mode
#       per-launch-config), sudo -n ncu --clock-control none --cache-control none.
# Production is stopped for the window and started at the end; the driver guard runs before and after every GPU step.
# usage (from $LAB): (setsid bash scratch/q4_l1_w12.sh <package commit> <binary> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/l1_w12"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; F="$LAB/runs/q4/bin/${2:?binary}"; QG="$LAB/runs/queue_20261207g"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
OV="$MODELS/qwen4/swift-attn-overlay@b4be5d4"
PROD=openclaw-qwen38-next.service
NC=/usr/local/cuda-12.3/bin/ncu
cd "$LAB" || exit 1
[ -x "$F" ] && [ -d "$OV" ] || { log "missing binary or overlay"; exit 1; }
log "package $PC; F $(sha256sum "$F" | cut -c1-16)"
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
busy() { local used; used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -ge 1024 ] && { log "$1 rc=98: GPU busy ($used MiB used)"; return 0; }; return 1; }
cp "$LAB/runs/q4/l0_w1/doc_8192.ids" "$LAB/runs/q4/l0_w1/doc_204800.ids" "$LAB/runs/q4/l1_w3/zh_8192.ids" "$LAB/runs/q4/l1_w3/rs_8192.ids" "$LAB/scratch/vocab_freq64k.txt" "$Q/" || exit 1
cfg() { local c="ASTRAL_Q4_IQ_MRX=1 ASTRAL_Q4_TOPK_SEG=1 ASTRAL_Q4_DRAFT_ATTN2=1 ASTRAL_Q4_DRAFT_VOCAB=$Q/vocab_freq64k.txt ASTRAL_Q4_PAR=1 ASTRAL_Q4_IQ_DQ=1"; case $1 in X1) echo "$c ASTRAL_Q4_ROUTER_FUSE=1";; X2) echo "$c ASTRAL_Q4_ROUTER_FUSE=2";; esac; }
g before
trap finish EXIT
sudo -n /usr/bin/systemctl stop "$PROD"; log "prod stop rc=$?"
for i in $(seq 90); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
log "GPU after stop: $(nvidia-smi --query-gpu=memory.used,clocks.sm,temperature.gpu,power.draw --format=csv,noheader)"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$D"/*.safetensors "$IQ" "$OV"/* > /dev/null 2>&1; log "page cache: read in $(( $(date +%s) - t0 )) s"
# S
busy S || { timeout 1800 "$F" selftest > "$Q/S_selftest.txt" 2>&1; log "S rc=$?: $(grep -cE 'PASS' "$Q/S_selftest.txt") PASS lines, $(grep -cE 'FAIL' "$Q/S_selftest.txt") FAIL lines, router_fused $(grep -c 'PASS.*astral_q4_router_fused' "$Q/S_selftest.txt") PASS / $(grep -c 'astral_q4_router_fused' "$Q/S_selftest.txt")"; g S; }
# V
W2=1,2,3,4,5,6,7,8,1,2,3,4,5,6,7,8
for c in doc_8192 doc_204800; do for o in 1 2; do
  if [ $o = 1 ]; then order="X1 X2"; else order="X2 X1"; fi
  for k in $order; do
    s="V_${c}_$k$o"; busy "$s" && continue
    env $E $(cfg $k) timeout 1800 "$F" qwen4-prof "$M" "$Q/$s" --capacity 206848 --tmax 4096 --decode 64 --verify $W2 --reps 16 --gap-ms 100 --draft "$D" @"$Q/$c.ids" > "$Q/$s.log" 2>&1
    log "$s rc=$?: $(grep -E '^qwen4-prof: [0-9]+ phases|rror' "$Q/$s.log" | tail -1 | cut -c1-200)"; g "$s"
  done
done; done
# P
for c in doc_204800 rs_8192; do for o in 1; do
  order="X1 X2"
  for k in $order; do
    s="P_${c}_$k$o"; busy "$s" && continue
    env $E $(cfg $k) timeout 3600 "$F" qwen4-spec "$M" "$D" "$Q/$s" --n 256 --capacity 206848 --tmax 4096 @"$Q/$c.ids" > "$Q/$s.log" 2>&1
    log "$s rc=$?: $(grep -E '^qwen4-spec|rror' "$Q/$s.log" | tail -1 | cut -c1-200)"; g "$s"
  done
done; done
# D
s=D_doc_204800_verify_4
KR='regex:^(astral_gemv_q8_0_x4r4|astral_q4_hc_mix_s4r256|astral_gemv_iq3_s_dq|astral_gemv_q8_0_x4|astral_gemv_bf16|astral_q4_router_fused_x8|astral_q4_idx_score_rt|astral_q4_attn_sparse8|astral_gemv_q8_0|astral_qw_gdn_recur|astral_q4_hc_inject_rms_2048|astral_q4_idx_topk_merge|astral_q4_idx_topk_seg)$'
SEC="--section SpeedOfLight --section Occupancy --section LaunchStats --section WarpStateStats --section SchedulerStats --section MemoryWorkloadAnalysis"
busy "$s" || {
  sudo -n "$NC" --profile-from-start off --clock-control none --cache-control none $SEC --metrics 'regex:smsp__average_warps_issue_stalled_.*_per_issue_active\.ratio' \
    -k "$KR" --filter-mode per-launch-config -c 2 --import-source no -f -o "$Q/$s" \
    env $E $(cfg X2) ASTRAL_PROF_PHASES=verify_4 timeout 5400 "$F" qwen4-prof "$M" "$Q/${s}_prof" --capacity 206848 --tmax 4096 --decode 4 --verify 1,2,4,8 --reps 1 --gap-ms 100 --draft "$D" @"$Q/doc_204800.ids" > "$Q/$s.log" 2>&1
  log "$s rc=$?: $(grep -cE '==PROF== Profiling' "$Q/$s.log") profiled"
  "$NC" --import "$Q/$s.ncu-rep" --page details --csv > "$Q/${s}_details.csv" 2> "$Q/$s.err"; log "$s details rc=$? $(wc -l < "$Q/${s}_details.csv") lines"
  "$NC" --import "$Q/$s.ncu-rep" --page raw --csv > "$Q/${s}_raw.csv" 2>> "$Q/$s.err"; log "$s raw rc=$? $(wc -l < "$Q/${s}_raw.csv") lines"
  g "$s"
}
g after
log "L1_W12_DONE"
