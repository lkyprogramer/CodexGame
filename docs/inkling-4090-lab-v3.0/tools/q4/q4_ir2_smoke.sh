#!/usr/bin/env bash
# Q4-21 step 14b smoke (HC_IRMS across visits too) (exploration only, no verdict): ASTRAL_Q4_HC_IRMS=1 (a layer's attention inject also normalises the
# streams for its MLP step, same bits) on top of h8b: prefill ms and hash (must be SAME) at 32,768 / 204,800 x2, then spec decode of
# S a1 / a3 x2 (plain tokens must be equal; decode ms per token old vs new).
# usage (from $LAB): (setsid bash scratch/q4_ir2_smoke.sh <package commit> <F commit, full> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/ir2_smoke"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; F0=""
QG="$LAB/runs/queue_20261207g"; R="$LAB/runs/q4/q417f_smoke"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
log "package $PC; F $FC; starting"
git -C src/astral fetch -q "$LAB/scratch/q4r_ir.bundle" +q4-m0:refs/heads/q4-m0; sleep 2
bash scratch/q4_precheck.sh "$LAB/scratch/q4r_ir.bundle" "$FC" "$Q/precheck" > "$Q/precheck.out" 2>&1
log "precheck rc=$?: $(grep -E '^(fmt|clippy|diag)' "$Q/precheck/precheck.txt" 2>/dev/null | tr '\n' ' ')"
bash scratch/safe_io.sh || { log "timing phase: not building"; exit 1; }
B() { CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" \
      CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" nice -n 19 "$@"; }
( cd src/q4m0 && [ "$(git rev-parse HEAD)" = "$FC" ] && B cargo build --release -j 2 -p astral-cli > "$Q/build.log" 2>&1 \
    && cp -p "$LAB/build/q4m0-target/release/astral" "$F" ) || { log "build failed (build.log)"; exit 1; }
log "built $(sha256sum "$F" | cut -c1-16)"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" > /dev/null; log "page cache: read in $(( $(date +%s) - t0 )) s"
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX ASTRAL_Q4_PROFILE ASTRAL_Q4_DENSE_KEEP ASTRAL_Q4_ARENA ASTRAL_Q4_DRAFT ASTRAL_SPEC_LOG ASTRAL_SAMPLE ASTRAL_Q4_IDX_ROWS ASTRAL_Q4_SPARSE_G ASTRAL_GDN_TWOPASS ASTRAL_Q4_DENSE_MMA ASTRAL_Q4_PLE_READERS ASTRAL_Q4_EXPERTS_GGUF ASTRAL_Q4_IQ_MMA ASTRAL_Q4_AHEAD ASTRAL_Q4_AHEAD_MB ASTRAL_Q4_AHEAD_V ASTRAL_Q4_AHEAD_UP ASTRAL_Q4_FAST_SMALL ASTRAL_Q4_GRAPH ASTRAL_Q4_REUSE ASTRAL_Q4_HC_Q8 ASTRAL_GEMV_NARROW ASTRAL_GEMV_ILP ASTRAL_Q8_WARP_ROWS ASTRAL_Q4_DRAFT_FLOOR ASTRAL_Q4_ATTN_MMA ASTRAL_Q4_HC_MMA ASTRAL_Q4_P1_ROUTER ASTRAL_Q4_IDX_MMA ASTRAL_GDN_R8 ASTRAL_Q4_GEMM_L ASTRAL_Q4_MOE_NOREP ASTRAL_Q4_HC_FUSE ASTRAL_Q4_IQ_PIPE ASTRAL_Q4_BF16_L ASTRAL_Q4_HC_IRMS
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
E="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_ARENA=1 ASTRAL_Q4_EXPERTS_GGUF=$IQ"
run() {  # tag, stem, binary, extra env, astral words...
  local tag=$1 stem=$2 bin=$3 xe=$4 used c; shift 4
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return; }
  env $E $xe timeout 3600 "$bin" "$@" > "$Q/$stem.log" 2>&1; c=$?
  log "$tag rc=$c: $(grep -E '^qwen4-spec|rror' "$Q/$stem.log" | tail -1 | cut -c1-200)"
  g "$stem"
}
X="ASTRAL_Q4_DENSE_MMA=f16 ASTRAL_Q4_TMAX=2048 ASTRAL_Q8_WARP_ROWS=4 ASTRAL_Q4_AHEAD=16 ASTRAL_Q4_AHEAD_V=0 ASTRAL_Q4_FAST_SMALL=1 ASTRAL_Q4_AHEAD_UP=1 ASTRAL_Q4_GRAPH=2 ASTRAL_Q4_DRAFT=q8"
g before
X="$X ASTRAL_Q4_DRAFT_FLOOR=0.35"
for r in 1 2; do for a in old new; do for f in "$QG/doc_32768.ids" "$QG/doc_204800.ids"; do
  n=$(basename "$f" .ids); x="ASTRAL_Q4_ATTN_MMA=1 ASTRAL_Q4_HC_MMA=1 ASTRAL_Q4_P1_ROUTER=1 ASTRAL_Q4_IDX_MMA=1 ASTRAL_GDN_R8=1 ASTRAL_Q4_GEMM_L=1 ASTRAL_Q4_MOE_NOREP=1 ASTRAL_Q4_HC_FUSE=1"; [ $a = new ] && x="$x ASTRAL_Q4_HC_IRMS=1"
  run "P $n $a $r" "P_${n}_${a}_$r" "$F" "$X ASTRAL_SPEC_HASH=1 $x" qwen4-spec "$M" none "$Q/P_${n}_${a}_$r" --n 64 --capacity 206848 --tmax 2048 @"$f"
done; done; done
for r in 1 2; do for a in old new; do for p in a1 a3; do
  x="ASTRAL_Q4_ATTN_MMA=1 ASTRAL_Q4_HC_MMA=1 ASTRAL_Q4_P1_ROUTER=1 ASTRAL_Q4_IDX_MMA=1 ASTRAL_GDN_R8=1 ASTRAL_Q4_GEMM_L=1 ASTRAL_Q4_MOE_NOREP=1 ASTRAL_Q4_HC_FUSE=1"; [ $a = new ] && x="$x ASTRAL_Q4_HC_IRMS=1"
  run "S $p $a $r" "S_${p}_${a}_$r" "$F" "$X $x" qwen4-spec "$M" "$D" "$Q/S_${p}_${a}_$r" --n 192 --tmax 2048 @"$QG/$p.ids"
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
        o, w = ld("P_%s_old_%d" % (n, r)), ld("P_%s_new_%d" % (n, r))
        if not (o and w): print(n, r, "MISSING"); continue
        print("%-10s r%d old %8.0f new %8.0f (%+.1f%%) hash %s tokens %s" % (n, r, o["prefill_ms"], w["prefill_ms"], (w["prefill_ms"] / o["prefill_ms"] - 1) * 100,
              "SAME" if w["prefill_hash"] == o["prefill_hash"] else "DIFF", "EQUAL" if w["tokens"] == o["tokens"] else "DIFF"))
for r in (1, 2):
    for p in ("a1", "a3"):
        try:
            o, w = [json.load(open(os.path.join(q, "S_%s_%s_%d.json" % (p, a, r)))) for a in ("old", "new")]
        except (OSError, ValueError): print("S", p, r, "MISSING"); continue
        ms = lambda j: j["spec"]["decode_ms"] / (len(j["spec"]["tokens"]) - 1)
        print("S %s r%d spec ms/token old %.3f new %.3f (%+.1f%%) rounds %d / %d plain %s spec %s" % (p, r, ms(o), ms(w), (ms(w) / ms(o) - 1) * 100, len(o["spec"]["rounds"]), len(w["spec"]["rounds"]),
              "EQUAL" if o["plain"]["tokens"] == w["plain"]["tokens"] else "DIFF", "EQUAL" if o["spec"]["tokens"] == w["spec"]["tokens"] else "DIFF"))
PY
log "SMOKE_DONE"
