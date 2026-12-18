#!/usr/bin/env bash
# Q4-21 hcw smoke (v3.0.400, exploration only, no verdict): ncu10 candidates 1 and 2, both bit-exact opt-ins on fork 24:
#   mw16  ASTRAL_Q4_BF16_MW=4  (HC dz GEMM: 16 warps per 32-row block instead of 8)
#   m64   ASTRAL_Q4_HC_MIX64=1 (fused HC mix + int8 quantise in 64-row blocks instead of 128)
#   both  the two together
# against base = the deployment kernel env (H18 + ARENA + PF_NL0 + Swift overlay), all on this commit's binary. selftest (bits and
# kernel times), then plain 32,768 / 204,800 x 2 rounds per arm (prefill hash and 64 tokens must equal base).
# usage (from $LAB): (setsid bash scratch/q4_hcw_smoke.sh <package commit> <F commit, full> <bundle, absolute> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/hcw_smoke"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}; BU=${3:?bundle}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
QG="$LAB/runs/queue_20261207g"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
log "package $PC; F $FC; starting"
git -C src/astral fetch -q "$BU" +q4-m0:refs/heads/q4-m0; sleep 2
bash scratch/q4_precheck.sh "$BU" "$FC" "$Q/precheck" > "$Q/precheck.out" 2>&1
log "precheck rc=$?: $(grep -E '^(fmt|clippy|diag)' "$Q/precheck/precheck.txt" 2>/dev/null | tr '\n' ' ')"
bash scratch/safe_io.sh || { log "timing phase: not building"; exit 1; }
B() { CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" \
      CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" nice -n 19 "$@"; }
( cd src/q4m0 && [ "$(git rev-parse HEAD)" = "$FC" ] && B cargo build --release -j 2 -p astral-cli > "$Q/build.log" 2>&1 \
    && cp -p "$LAB/build/q4m0-target/release/astral" "$F" ) || { log "build failed (build.log)"; exit 1; }
log "built $(sha256sum "$F" | cut -c1-16)"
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
OV="$MODELS/qwen4/swift-attn-overlay@b4be5d4"
H17="$H16 ASTRAL_GDN_R8U=4"; H18="$H17 ASTRAL_Q4_BF16_MW=1"
H17="$H16 ASTRAL_GDN_R8U=4"; H18="$H17 ASTRAL_Q4_BF16_MW=1"
[ -d "$OV" ] || { log "no overlay $OV"; exit 1; }
E="$H18 ASTRAL_Q4_ARENA=1 ASTRAL_Q4_PF_NL0=1 ASTRAL_Q4_OVERLAY=$OV ASTRAL_SPEC_HASH=1"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" "$OV"/* > /dev/null 2>&1; log "page cache: read in $(( $(date +%s) - t0 )) s"
g before
timeout 900 "$F" selftest > "$Q/K.log" 2>&1; log "selftest rc=$?: $(grep -E 'cases passed' "$Q/K.log" | tail -1)"
grep -E '^FAIL' "$Q/K.log" | head -5 | cut -c1-260 >> "$Q/STATUS"
grep -A1 -E 'astral_(gemm_bf16_f16_mw(16|r|3)?|q4_hc_mix_mma(64)?_?q) ' "$Q/K.log" > "$Q/K_hc.txt"
g selftest
run() {  # tag, stem, extra env, astral words...
  local tag=$1 stem=$2 xe=$3 used c; shift 3
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return; }
  env $xe timeout 3600 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
  log "$tag rc=$c: $(grep -E '^qwen4-spec|rror' "$Q/$stem.log" | tail -1 | cut -c1-200)"
  g "$stem"
}
for r in 1 2; do for a in base mw16 m64 both; do for n in doc_32768 doc_204800; do
  case $a in base) x="" ;; mw16) x="ASTRAL_Q4_BF16_MW=4" ;; m64) x="ASTRAL_Q4_HC_MIX64=1" ;; both) x="ASTRAL_Q4_BF16_MW=4 ASTRAL_Q4_HC_MIX64=1" ;; esac
  run "P $n $a $r" "P_${n}_${a}_$r" "$E $x" qwen4-spec "$M" none "$Q/P_${n}_${a}_$r" --n 64 --capacity 206848 --tmax 4096 @"$QG/$n.ids"
done; done; done
g after
python3 -IB - "$Q" > "$Q/cmp.txt" 2>&1 <<'PY'
import json, os, sys
q = sys.argv[1]
def ld(s):
    try: return json.load(open(os.path.join(q, s + ".json")))["plain"]
    except (OSError, ValueError, KeyError): return None
for r in (1, 2):
    for n in ("doc_32768", "doc_204800"):
        o = ld("P_%s_base_%d" % (n, r))
        for a in ("mw16", "m64", "both"):
            w = ld("P_%s_%s_%d" % (n, a, r))
            if not (o and w): print(n, r, a, "MISSING"); continue
            print("%-10s r%d %-4s base %8.0f arm %8.0f (%+.1f%%) hash %s tokens %s" % (n, r, a, o["prefill_ms"], w["prefill_ms"], (w["prefill_ms"] / o["prefill_ms"] - 1) * 100,
                  "SAME" if w["prefill_hash"] == o["prefill_hash"] else "DIFF", "EQUAL" if w["tokens"] == o["tokens"] else "DIFF"))
PY
rm -f "$Q"/P_*.json.tmp
log "SMOKE_DONE"
