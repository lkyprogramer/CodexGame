#!/usr/bin/env bash
# L4 window 26 (v3.0.431): magnitude of the HC residual streams, to judge f16 storage for the prefill streams (HX37 held the BF16 form:
# think 97 -> 92). f16 keeps 3 more significand bits than BF16 but overflows past 65504. Binary 937b211 on the f32 path (dump / trace
# never take the BF16 streams), production configuration B with ASTRAL_Q4_SCRATCH_ALIAS=0 (traces keep the kept blocks).
#   T   qwen4-gpu trace of the first 128 tokens of doc_8192, zh_8192 and rs_8192: every layer's output streams.
#   D   qwen4-gpu --dump-layers 0,10,20,30,39 over the first 2048 tokens of the same texts: layer input / output streams.
#   Per array: max |x|, values over 16384 / 32768 / 65504, values under 6.1e-5 (f16 subnormal), rms; the dumps are deleted after.
# Production is stopped for the window and started at the end; the driver guard runs before and after every GPU step.
# usage (from $LAB): (setsid bash scratch/q4_l4_w26.sh <package commit> <binary> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/l4_w26"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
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
busy() { local used; used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -ge 1024 ] && { log "$1 rc=98: GPU busy ($used MiB used)"; return 0; }; return 1; }
cp "$LAB/runs/q4/l0_w1/doc_8192.ids" "$LAB/runs/q4/l0_w1/doc_204800.ids" "$LAB/runs/q4/l1_w3/zh_8192.ids" "$LAB/runs/q4/l1_w15/rs_8192.ids" "$LAB/scratch/vocab_freq64k.txt" "$Q/" || exit 1
cfg() { local c="ASTRAL_Q4_IQ_MRX=1 ASTRAL_Q4_TOPK_SEG=1 ASTRAL_Q4_DRAFT_ATTN2=1 ASTRAL_Q4_DRAFT_VOCAB=$Q/vocab_freq64k.txt ASTRAL_Q4_PAR=1 ASTRAL_Q4_IQ_DQ=1"; c="$c ASTRAL_Q4_ROUTER_FUSE=2 ASTRAL_Q4_AHEAD_V=16 ASTRAL_Q4_AHEAD_VMAX=3"; c="$c ASTRAL_Q4_HEAD=hybrid"; case $1 in B) echo "$c";; BF) echo "$c ASTRAL_Q4_PF_BF16S=1";; esac; }
g before
trap finish EXIT
sudo -n /usr/bin/systemctl stop "$PROD"; log "prod stop rc=$?"
for i in $(seq 90); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
log "GPU after stop: $(nvidia-smi --query-gpu=memory.used,clocks.sm,temperature.gpu,power.draw --format=csv,noheader)"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$D"/*.safetensors "$IQ" "$OV"/* > /dev/null 2>&1; log "page cache: read in $(( $(date +%s) - t0 )) s"
for c in doc_8192 zh_8192 rs_8192; do
  python3 -IB - "$Q/$c.ids" "$Q/${c}_128.ids" "$Q/${c}_2048.ids" <<'PY'
import sys
ids = open(sys.argv[1]).read().replace(",", " ").split()
open(sys.argv[2], "w").write(" ".join(ids[:128]) + "\n"); open(sys.argv[3], "w").write(" ".join(ids[:2048]) + "\n")
PY
done
stats() {  # file, hidden width per row
  python3 -IB - "$1" 8192 <<'PY'
import array, math, sys
a = array.array("f"); a.frombytes(open(sys.argv[1], "rb").read())
w = int(sys.argv[2]); n = len(a)
mx = max(max(a), -min(a)); big = [sum(1 for v in a if abs(v) > t) for t in (16384.0, 32768.0, 65504.0)]
tiny = sum(1 for v in a if v != 0.0 and abs(v) < 6.1e-5); rms = math.sqrt(sum(v * v for v in a) / max(n, 1))
print("%s values %d max|x| %.1f over16k %d over32k %d over65504 %d tiny %d (%.4f%%) rms %.3f" % (sys.argv[1].rsplit("/", 1)[-1], n, mx, *big, tiny, 100.0 * tiny / max(n, 1), rms))
PY
}
# T
for c in doc_8192 zh_8192 rs_8192; do
  s="T_$c"; busy "$s" && continue
  env $E $(cfg B) ASTRAL_Q4_SCRATCH_ALIAS=0 timeout 1800 "$F" qwen4-gpu "$M" "$Q/$s" @"$Q/${c}_128.ids" > "$Q/$s.log" 2>&1
  log "$s rc=$?: $(grep -E 'rror' "$Q/$s.log" | tail -1 | cut -c1-200)"; g "$s"
  python3 -IB - "$Q/$s.layers.f32" 128 >> "$Q/stats.txt" <<'PY'
import array, sys
a = array.array("f"); a.frombytes(open(sys.argv[1], "rb").read())
per = int(sys.argv[2]) * 8192; L = len(a) // per
out = []
for l in range(L):
    s = a[l * per:(l + 1) * per]; m = max(max(s), -min(s)); out.append("%d:%.0f" % (l, m))
print("%s layer max|x|: %s" % (sys.argv[1].rsplit("/", 1)[-1], " ".join(out)))
PY
  rm -f "$Q/$s.layers.f32" "$Q/$s.logits.f32"
done
# D
for c in doc_8192 zh_8192 rs_8192; do
  s="D_$c"; busy "$s" && continue
  env $E $(cfg B) ASTRAL_Q4_SCRATCH_ALIAS=0 timeout 1800 "$F" qwen4-gpu "$M" "$Q/$s" --dump-layers 0,10,20,30,39 --capacity 8192 @"$Q/${c}_2048.ids" > "$Q/$s.log" 2>&1
  log "$s rc=$?: $(grep -E 'dumped|rror' "$Q/$s.log" | tail -1 | cut -c1-200)"; g "$s"
  for f in "$Q/$s".L*.in.f32 "$Q/$s".L*.out.f32; do stats "$f" >> "$Q/stats.txt"; done
  rm -f "$Q/$s".L*.f32
done
g after
log "L4_W26_DONE"
