#!/usr/bin/env bash
# L0 window 1 (v3.0.420, measurement only, no verdict): the speculative verify against its floor (plan
# docs/Qwen4_4090_Limit_First_Plan_20261213.md §2.3 / §3 L0a, L0b, L0e), narrowed to a warm verify after review: fixed input
# and widths, the distinct experts each width routes to, bytes from the profiler, gains from times without one.
# Production is stopped for the window (user authorisation 2026-12-13) and started at the end; the driver guard runs before
# and after every GPU step (rc 3: stop, production left stopped, notify).
#   B  l0_ceil.cu: streaming read by bytes per launch (in a graph), empty graph-node cost, cuBLASLt INT8 / F16 / BF16.
#   W  qwen4-prof, no profiler, no route log: DFlash2 draft attached, tmax 4096, decode 64, verify widths 1..8 twice x 16 reps
#      (the second pass is the warm one), on doc_8192 and doc_204800, ASTRAL_MOE_GROUP=1 / 0 in 5 AB/BA pairs (GPT §3.1).
#   R  the same with ASTRAL_Q4_ROUTE_LOG=1, widths 1..8 x 2 reps: distinct routed experts per visit and width (fixed input:
#      the anchor and the decoded tokens). And qwen4-spec --n 256 with ASTRAL_Q4_ROUTE_LOG=1 ASTRAL_SPEC_CHANCE=1 on
#      doc_8192 and doc_204800: the experts, drafts, chances and accepted of real rounds (times there carry the log's copies).
#   N  ncu (sudo -n; --clock-control none, --cache-control none: the warm state of a decode; one-pass metrics: DRAM and L2
#      bytes, time, launch shape per kernel) of verify_1, verify_2, verify_4, verify_8 at reps 2 (ASTRAL_PROF_PHASES; each
#      width's range starts after its first repetition) on doc_8192 and doc_204800.
# Binary astral-q4-36decd2f: the deployed 4dfa4c4 plus the profiler ranges and the route log (both off by default; serving
# path unchanged).
# usage (from $LAB): (setsid bash scratch/q4_l0_w1.sh <package commit> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/l0_w1"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; F="$LAB/runs/q4/bin/astral-q4-36decd2f"; QG="$LAB/runs/queue_20261207g"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
OV="$MODELS/qwen4/swift-attn-overlay@b4be5d4"
PROD=openclaw-qwen38-next.service
NC=/usr/local/cuda-12.3/bin/ncu
cd "$LAB" || exit 1
[ -x "$F" ] && [ -d "$OV" ] && [ -s scratch/l0_ceil.cu ] || { log "missing binary, overlay or l0_ceil.cu"; exit 1; }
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
python3 -I -c 'import sys; open(sys.argv[2], "w").write(" ".join(open(sys.argv[1]).read().split()[:8192]))' "$QG/doc_32768.ids" "$Q/doc_8192.ids"
cp "$QG/doc_204800.ids" "$Q/"
"$LAB/toolchains/cuda-12.8/bin/nvcc" -O3 -arch=sm_89 -o "$Q/l0_ceil" scratch/l0_ceil.cu -lcublasLt > "$Q/nvcc.log" 2>&1 || { log "nvcc failed"; exit 1; }
g before
trap finish EXIT
sudo -n /usr/bin/systemctl stop "$PROD"; log "prod stop rc=$?"
for i in $(seq 90); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
log "GPU after stop: $(nvidia-smi --query-gpu=memory.used,clocks.sm,temperature.gpu,power.draw --format=csv,noheader)"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$D"/*.safetensors "$IQ" "$OV"/* > /dev/null 2>&1; log "page cache: read in $(( $(date +%s) - t0 )) s"
# B
busy B || { LD_LIBRARY_PATH="$LAB/toolchains/cuda-12.8/targets/x86_64-linux/lib" timeout 900 "$Q/l0_ceil" > "$Q/B_ceil.jsonl" 2>&1; log "B rc=$?: $(grep -c . "$Q/B_ceil.jsonl") lines"; g B; }
# W
W2=1,2,3,4,5,6,7,8,1,2,3,4,5,6,7,8
for c in doc_8192 doc_204800; do for p in 1 2 3 4 5; do
  if [ $((p % 2)) = 1 ]; then order="1 0"; else order="0 1"; fi
  for gv in $order; do
    s="W_${c}_g${gv}_$p"; busy "$s" && continue
    env $E ASTRAL_MOE_GROUP=$gv timeout 1800 "$F" qwen4-prof "$M" "$Q/$s" --capacity 206848 --tmax 4096 --decode 64 --verify $W2 --reps 16 --gap-ms 100 --draft "$D" @"$Q/$c.ids" > "$Q/$s.log" 2>&1
    log "$s rc=$?: $(grep -E '^qwen4-prof: [0-9]+ phases|rror' "$Q/$s.log" | tail -1 | cut -c1-200)"; g "$s"
  done
done; done
# R
for c in doc_8192 doc_204800; do
  s="R_$c"; busy "$s" && continue
  env $E ASTRAL_Q4_ROUTE_LOG=1 timeout 1800 "$F" qwen4-prof "$M" "$Q/$s" --capacity 206848 --tmax 4096 --decode 8 --verify 1,2,3,4,5,6,7,8 --reps 2 --gap-ms 100 --draft "$D" @"$Q/$c.ids" > "$Q/$s.log" 2>&1
  log "$s rc=$?: $(grep -E '^qwen4-prof: [0-9]+ phases|rror' "$Q/$s.log" | tail -1 | cut -c1-200)"; g "$s"
  s="RS_$c"; busy "$s" && continue
  env $E ASTRAL_Q4_ROUTE_LOG=1 ASTRAL_SPEC_CHANCE=1 timeout 3600 "$F" qwen4-spec "$M" "$D" "$Q/$s" --n 256 --capacity 206848 --tmax 4096 @"$Q/$c.ids" > "$Q/$s.log" 2>&1
  log "$s rc=$?: $(grep -E '^qwen4-spec|rror' "$Q/$s.log" | tail -1 | cut -c1-200)"; g "$s"
done
# N
NMET=dram__bytes_read.sum,dram__bytes_write.sum,lts__t_bytes.sum,gpu__time_duration.sum,launch__grid_size,launch__block_size,launch__registers_per_thread
for c in doc_8192 doc_204800; do
  s="N_$c"; busy "$s" && continue
  sudo -n "$NC" --profile-from-start off --clock-control none --cache-control none --metrics "$NMET" --import-source no -f -o "$Q/$s" \
    env $E ASTRAL_PROF_PHASES=verify_1,verify_2,verify_4,verify_8 timeout 5400 "$F" qwen4-prof "$M" "$Q/${s}_prof" --capacity 206848 --tmax 4096 --decode 4 --verify 1,2,4,8 --reps 2 --gap-ms 100 --draft "$D" @"$Q/$c.ids" > "$Q/$s.log" 2>&1
  log "$s rc=$?: $(grep -E '^qwen4-prof: [0-9]+ phases|==ERROR==|rror' "$Q/$s.log" | tail -2 | cut -c1-200 | tr '\n' ' '); passes: $(grep -oE '[0-9]+ pass(es)?' "$Q/$s.log" | sort | uniq -c | tr '\n' ' ')"; g "$s"
  "$NC" --import "$Q/$s.ncu-rep" --page raw --csv --metrics "$NMET" > "$Q/$s.csv" 2> "$Q/$s.err"; log "$s csv rc=$? $(wc -l < "$Q/$s.csv") lines"
  rm -f "$Q/$s.ncu-rep"
done
g after
log "L0_W1_DONE"
