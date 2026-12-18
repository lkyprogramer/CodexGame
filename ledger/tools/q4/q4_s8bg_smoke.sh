#!/usr/bin/env bash
# Q4-21 step 75 smoke (diagnosis, no verdict): P13 G8 FAIL (spec ms per round +4.8%). Spec runs (q8 draft, arena, floor 0.35) of
# h18b vs h18b + one opt-in each: seg (TOPK_SEG), st (GEMV_ST), mb (ARGMAX_MB + NOREP1); a2 / l (192 tokens) and doc_204800 (256)
# x2. Same binary; ms per round and equality to plain greedy are the figures of interest.
#
# usage (from $LAB): (setsid bash scratch/q4_s8bg_smoke.sh <package commit> <F commit, full> <bundle, absolute> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/s8bg_smoke"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}; BU=${3:?bundle}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
QG="$LAB/runs/queue_20261207g"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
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
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" "$D"/*.safetensors > /dev/null; log "page cache: read in $(( $(date +%s) - t0 )) s"
export CUDA_MODULE_LOADING=EAGER
for v in $(compgen -v ASTRAL_); do unset "$v"; done
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
HK="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_EXPERTS_GGUF=$IQ ASTRAL_Q4_DENSE_MMA=f16 ASTRAL_Q8_WARP_ROWS=4 ASTRAL_Q4_AHEAD=16 ASTRAL_Q4_AHEAD_V=0 ASTRAL_Q4_FAST_SMALL=1 ASTRAL_Q4_AHEAD_UP=1 ASTRAL_Q4_GRAPH=2"
H9="$HK ASTRAL_Q4_TMAX=2048 ASTRAL_Q4_ATTN_MMA=1 ASTRAL_Q4_HC_MMA=1 ASTRAL_Q4_P1_ROUTER=1 ASTRAL_Q4_IDX_MMA=1 ASTRAL_GDN_R8=1 ASTRAL_Q4_GEMM_L=1 ASTRAL_Q4_MOE_NOREP=1 ASTRAL_Q4_HC_FUSE=1 ASTRAL_Q4_BF16_L=1 ASTRAL_Q4_HC_IRMS=1 ASTRAL_Q4_PF_OVERLAP=1"
S8="ASTRAL_Q4_DENSE_S8=1 ASTRAL_Q4_IQ_S8=1 ASTRAL_Q4_TOPK2=1 ASTRAL_Q4_IQ_T128=1 ASTRAL_Q4_BF16_M=1"
SD="ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_DRAFT_FLOOR=0.35"
run() {  # tag, stem, extra env, astral words...
  local tag=$1 stem=$2 xe=$3 used c S; shift 3
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return; }
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  env $xe timeout 3600 "${FB:-$F}" "$@" > "$Q/$stem.log" 2>&1; c=$?
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(grep -E '^qwen4-spec|rror' "$Q/$stem.log" | tail -1 | cut -c1-200)"
  g "$stem"
}
g before
timeout 900 "$F" selftest > "$Q/K.log" 2>&1; log "selftest rc=$?: $(grep -E 'cases passed' "$Q/K.log" | tail -1)"
grep -E '^FAIL' "$Q/K.log" | head -5 | cut -c1-260 >> "$Q/STATUS"
H12="$H9 $S8 ASTRAL_Q4_ATTN_NS=4 ASTRAL_Q4_SWQ8=1 ASTRAL_Q4_SCRATCH_ALIAS=1 ASTRAL_Q4_TMAX=4096"
N9="ASTRAL_Q4_IQ_RAW=1 ASTRAL_Q4_S8_SC=1 ASTRAL_GDN_R8V=1 ASTRAL_Q4_ATTN_KV1=1 ASTRAL_Q4_HC_MIX2=1 ASTRAL_Q4_HC_LAZY=1 ASTRAL_Q4_IQ_W8=1 ASTRAL_Q4_PREQ=1 ASTRAL_Q4_IQ_SWQ=1 ASTRAL_Q4_COMB_INJ=1 ASTRAL_Q4_QX_SHARE=1 ASTRAL_Q4_MIX_Q=1"
run "W" "W" "$H12 $N9" qwen4-spec "$M" none "$Q/W" --n 4 --capacity 206848 --tmax 4096 @"$QG/doc_32768.ids"
for r in 1 2; do for a in base seg st mb; do for p in a2 l doc_204800; do
  x="$N9 ASTRAL_Q4_S8_LW=1 ASTRAL_Q4_IDX_G=1 ASTRAL_Q4_TOPK3=1 ASTRAL_Q4_IQ_LB=1 ASTRAL_Q4_ATTN_VT=3 ASTRAL_GDN_R8U=4 ASTRAL_Q4_BF16_MW=1"; case $a in seg) x="$x ASTRAL_Q4_TOPK_SEG=1" ;; st) x="$x ASTRAL_Q4_GEMV_ST=1" ;; mb) x="$x ASTRAL_Q4_ARGMAX_MB=1 ASTRAL_Q4_NOREP1=1" ;; esac
  nn=192; cap=""; [ $p = doc_204800 ] && { nn=256; cap="--capacity 206848"; }
  run "S $p $a $r" "S_${p}_${a}_$r" "$H12 $x $SD ASTRAL_SPEC_HASH=1" qwen4-spec "$M" "$D" "$Q/S_${p}_${a}_$r" --n $nn $cap --tmax 4096 @"$QG/$p.ids"
done; done; done
grep -A1 -E '(astral_q4_argmax_part|q4_argmax_rows) ' "$Q/K.log" > "$Q/K_mb.txt"
g after
python3 -IB - "$Q" > "$Q/cmp.txt" 2>&1 <<'PY'
import json, os, sys
q = sys.argv[1]
def lj(n):
    try: return json.load(open(os.path.join(q, n + ".json")))
    except (OSError, ValueError): return None
for p in ("a2", "l", "doc_204800"):
    for r in (1, 2):
        o = lj("S_%s_base_%d" % (p, r))
        if not o: print(p, r, "base missing"); continue
        bo = o["spec"]["decode_ms"] / len(o["spec"]["rounds"])
        for a in ("seg", "st", "mb"):
            w = lj("S_%s_%s_%d" % (p, a, r))
            if not w: print(p, r, a, "missing"); continue
            bw = w["spec"]["decode_ms"] / len(w["spec"]["rounds"])
            print("%-10s r%d %-4s ms/round %.3f vs base %.3f (%+.1f%%) rounds %d/%d tokens %s" % (p, r, a, bw, bo, (bw / bo - 1) * 100,
                  len(w["spec"]["rounds"]), len(o["spec"]["rounds"]), "EQUAL" if w["spec"]["tokens"] == o["spec"]["tokens"] else "DIFF"))
PY
log "SMOKE_DONE"
