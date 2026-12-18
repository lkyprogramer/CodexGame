#!/usr/bin/env bash
# LQ-R03 LT probe (v3.0.411, exploration only): why serve --loop --passes 1 differs from the trunk (LS smoke: 3 of 4 sampled texts part
# within 5 tokens). qwen4-gpu greedy (--generate 64, capacity 8192) on a1 for the trunk (b) and --loop v2.2 --passes 1 (t1) under the
# LS kernel env E and under HK alone (the Q4-17 base without the Q4-21 opt-ins); generated ids compared per env. Binary fork 26 (LS build).
# usage (from $LAB): (setsid bash scratch/q4_lt_probe.sh <package commit> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/lt_probe"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; F="$LAB/runs/q4/bin/astral-q4-5427a1e3"; QG="$LAB/runs/queue_20261207g"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; LQ="$LAB/dl_lq_v22"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
OV="$MODELS/qwen4/swift-attn-overlay@b4be5d4"
cd "$LAB" || exit 1
[ -x "$F" ] || { log "no binary $F"; exit 1; }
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
E="$H18 ASTRAL_Q4_ARENA=1 ASTRAL_Q4_PF_NL0=1 ASTRAL_Q4_OVERLAY=$OV ASTRAL_GDN_R8U=5 ASTRAL_Q4_HC_MIX64=1 ASTRAL_Q4_GPU_SAMPLE=1"
g before
run() {  # tag, env, extra words
  local tag=$1 e=$2 used; shift 2
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return; }
  env $e timeout 1800 "$F" qwen4-gpu "$M" "$Q/$tag" --capacity 8192 --generate 64 "$@" @"$QG/a1.ids" > "$Q/$tag.log" 2>&1
  log "$tag rc=$?: $(tail -1 "$Q/$tag.log" | cut -c1-160)"; g "$tag"
}
for ev in E HK H13; do
  case $ev in E) e="$E" ;; HK) e="$HK" ;; H13) e="$H13" ;; esac
  run "b_$ev" "$e"
  run "t1_$ev" "$e" --loop "$LQ" --passes 1
done
g after
python3 -IB - "$Q" > "$Q/cmp.txt" 2>&1 <<'PY'
import json, os, sys
q = sys.argv[1]
def ids(t):
    try: return json.load(open(os.path.join(q, t + ".json")))["generate"]["ids"]
    except (OSError, ValueError, KeyError) as e: return None
for ev in ("E", "HK", "H13"):
    b, t = ids("b_" + ev), ids("t1_" + ev)
    if b is None or t is None: print(ev, "MISSING"); continue
    n = next((i for i, (x, y) in enumerate(zip(b, t)) if x != y), None)
    print("%-4s b vs t1: %s (first diff at %s of %d)" % (ev, "EQUAL" if b == t else "DIFF", n, len(b)))
for a in ("b", "t1"):
    x, y = ids(a + "_E"), ids(a + "_HK")
    if x and y: print("%s E vs HK: %s" % (a, "EQUAL" if x == y else "DIFF"))
PY
rm -f "$Q"/*.json.tmp
log "LT_DONE"
