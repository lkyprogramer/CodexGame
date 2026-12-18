#!/usr/bin/env bash
# Q4-22 AV smoke (v3.0.408, exploration only, no verdict): L2 read-ahead in verify launches. The deployment env has ASTRAL_Q4_AHEAD_V=0
# (v3.0.268: spec unchanged then); D1 shows verify dense q8 GEMV at 2.5 ms/round vs 1.1 ms per plain step (plain reads ahead). Arms AHEAD_V = 0 (base),
# 4, 8, 16 blocks on the v3.0.406 deployment kernel env, binary astral-q4-805bf505, no build; qwen4-spec --n 256 on a1 a3 l doc_204800, 2 interleaved
# rounds; spec ms/round and ms/token vs base, tokens must equal base (read-ahead only touches L2).
# usage (from $LAB): (setsid bash scratch/q4_av_smoke.sh <package commit> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/av_smoke"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; F="$LAB/runs/q4/bin/astral-q4-805bf505"; QG="$LAB/runs/queue_20261207g"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
OV="$MODELS/qwen4/swift-attn-overlay@b4be5d4"
cd "$LAB" || exit 1
[ -x "$F" ] && [ -d "$OV" ] || { log "missing binary or overlay"; exit 1; }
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
E="$H18 ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_DRAFT_FLOOR=0.35 ASTRAL_Q4_PF_NL0=1 ASTRAL_Q4_OVERLAY=$OV ASTRAL_GDN_R8U=5 ASTRAL_Q4_HC_MIX64=1"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$D"/*.safetensors "$IQ" "$OV"/* > /dev/null 2>&1; log "page cache: read in $(( $(date +%s) - t0 )) s"
busy() { local used; used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -ge 1024 ] && { log "$1 rc=98: GPU busy ($used MiB used)"; return 0; }; return 1; }
g before
for r in 1 2; do for p in a1 a3 l doc_204800; do for v in 0 4 8 16; do
  s="S_${p}_v${v}_$r"; busy "$s" && continue
  env $E ASTRAL_Q4_AHEAD_V=$v timeout 3600 "$F" qwen4-spec "$M" "$D" "$Q/$s" --n 256 --capacity 206848 --tmax 4096 @"$QG/$p.ids" > "$Q/$s.log" 2>&1
  log "$s rc=$?: $(grep -E '^qwen4-spec|rror' "$Q/$s.log" | tail -1 | cut -c1-200)"; g "$s"
done; done; done
g after
python3 -IB - "$Q" > "$Q/cmp.txt" 2>&1 <<'PY'
import json, os, sys
q = sys.argv[1]
def ld(s):
    try: return json.load(open(os.path.join(q, s + ".json")))
    except (OSError, ValueError): return None
for r in (1, 2):
    for p in ("a1", "a3", "l", "doc_204800"):
        o = ld("S_%s_v0_%d" % (p, r))
        if not o: print(p, r, "base MISSING"); continue
        bo = o["spec"]["decode_ms"] / len(o["spec"]["rounds"]); bp = o["plain"]["decode_ms"] / o["plain"]["steps"]
        for v in (4, 8, 16):
            w = ld("S_%s_v%d_%d" % (p, v, r))
            if not w: print(p, r, v, "MISSING"); continue
            bw = w["spec"]["decode_ms"] / len(w["spec"]["rounds"]); vb = sum(x["verify_ms"] for x in o["spec"]["rounds"]) / len(o["spec"]["rounds"]); vw = sum(x["verify_ms"] for x in w["spec"]["rounds"]) / len(w["spec"]["rounds"])
            print("%-10s r%d v%-2d ms/round %.3f vs %.3f (%+.1f%%) verify %.3f vs %.3f (%+.1f%%) plain/step %.3f vs %.3f rounds %d/%d tokens %s" % (p, r, v, bw, bo, (bw / bo - 1) * 100, vw, vb, (vw / vb - 1) * 100,
                  w["plain"]["decode_ms"] / w["plain"]["steps"], bp, len(w["spec"]["rounds"]), len(o["spec"]["rounds"]), "EQUAL" if w["spec"]["tokens"] == o["spec"]["tokens"] else "DIFF"))
PY
rm -f "$Q"/S_*.json.tmp
log "AV_DONE"
