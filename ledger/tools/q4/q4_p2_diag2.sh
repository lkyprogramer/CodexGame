#!/usr/bin/env bash
# Q4-21 P2 diagnosis 2 (exploration only, no verdict). Diagnosis 1 (v3.0.283): the seven options at tmax 1024 make spec decode of
# S a3 2.8% slower than h7, tmax 4096 alone does not; cold prefill at tmax 2048 is 32.8 s against 30.6 s at 4096 and 33.5 s at 1024.
# Fork 1f706c8 (built here) adds scratch trims that keep every bit (MOE_NOREP: replicated rows for 8 tokens and P1 activations
# per token; the PLE key and gated rows reuse n and y; HC_FUSE drops the dot-product scratch). Runs: S a3 spec x3 for h7, o1 and
# o1 without each option (x0 .. x6); L 204,800 spec at tmax 2048 with the options (m2n, plain tokens must equal P2 Lt) and with
# HC_FUSE too (m2f), free memory at the end; cold prefill of doc 204,800 at tmax 2048 with the options and HC_FUSE, x2.
# usage (from $LAB): (setsid bash scratch/q4_p2_diag2.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/p2_diag2"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
FC=1f706c8ec6306cea0d1afb884709f376fa697fac
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; E7="$LAB/runs/queue_20261207e"; QG="$LAB/runs/queue_20261207g"; PY="$LAB/venv/bin/python"
CORPUS="$LAB/runs/t17/inputs/corpus.txt"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
log "F $FC"
git -C src/astral fetch -q "$LAB/scratch/q4r_p2b.bundle" +q4-m0:refs/heads/q4-m0; sleep 2
bash scratch/q4_precheck.sh "$LAB/scratch/q4r_p2b.bundle" "$FC" "$Q/precheck" > "$Q/precheck.out" 2>&1
log "precheck rc=$?: $(grep -E '^(fmt|clippy|diag)' "$Q/precheck/precheck.txt" 2>/dev/null | tr '\n' ' ')"
bash scratch/safe_io.sh || { log "timing phase: not building"; exit 1; }
B() { CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" \
      CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" nice -n 19 "$@"; }
( cd src/q4m0 && [ "$(git rev-parse HEAD)" = "$FC" ] && B cargo build --release -j 2 -p astral-cli > "$Q/build.log" 2>&1 \
    && cp -p "$LAB/build/q4m0-target/release/astral" "$F" ) || { log "build failed (build.log)"; exit 1; }
log "binary $(sha256sum "$F" | cut -c1-16)"
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX ASTRAL_Q4_PROFILE ASTRAL_Q4_DENSE_KEEP ASTRAL_Q4_ARENA ASTRAL_Q4_DRAFT ASTRAL_SPEC_LOG ASTRAL_SAMPLE ASTRAL_Q4_IDX_ROWS ASTRAL_Q4_SPARSE_G ASTRAL_GDN_TWOPASS ASTRAL_Q4_DENSE_MMA ASTRAL_Q4_PLE_READERS ASTRAL_Q4_EXPERTS_GGUF ASTRAL_Q4_IQ_MMA ASTRAL_Q4_AHEAD ASTRAL_Q4_AHEAD_V ASTRAL_Q4_AHEAD_MB ASTRAL_Q8_WARP_ROWS ASTRAL_Q8_WARP_ROWS_MIN_N ASTRAL_Q4_DRAFT_FLOOR ASTRAL_Q4_REUSE ASTRAL_SPEC_CHANCE ASTRAL_Q4_HC_Q8 ASTRAL_GEMV_NARROW ASTRAL_Q4_FAST_SMALL ASTRAL_Q4_AHEAD_UP ASTRAL_GEMV_ILP ASTRAL_Q4_GRAPH ASTRAL_Q4_ATTN_MMA ASTRAL_Q4_HC_MMA ASTRAL_Q4_P1_ROUTER ASTRAL_Q4_IDX_MMA ASTRAL_GDN_R8 ASTRAL_Q4_GEMM_L ASTRAL_Q4_MOE_NOREP ASTRAL_Q4_HC_FUSE
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
HK="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_EXPERTS_GGUF=$IQ ASTRAL_Q4_DENSE_MMA=f16 ASTRAL_Q8_WARP_ROWS=4 ASTRAL_Q4_AHEAD=16 ASTRAL_Q4_AHEAD_V=0 ASTRAL_Q4_FAST_SMALL=1 ASTRAL_Q4_AHEAD_UP=1 ASTRAL_Q4_GRAPH=2"
OP="ASTRAL_Q4_ATTN_MMA=1 ASTRAL_Q4_HC_MMA=1 ASTRAL_Q4_P1_ROUTER=1 ASTRAL_Q4_IDX_MMA=1 ASTRAL_GDN_R8=1 ASTRAL_Q4_GEMM_L=1 ASTRAL_Q4_MOE_NOREP=1"
SD="ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_DRAFT_FLOOR=0.35"
armenv() { case $1 in h7) echo "$HK ASTRAL_Q4_TMAX=1024 $SD" ;; o1) echo "$HK ASTRAL_Q4_TMAX=1024 $OP $SD" ;; x0) echo "$HK ASTRAL_Q4_TMAX=1024 ASTRAL_Q4_HC_MMA=1 ASTRAL_Q4_P1_ROUTER=1 ASTRAL_Q4_IDX_MMA=1 ASTRAL_GDN_R8=1 ASTRAL_Q4_GEMM_L=1 ASTRAL_Q4_MOE_NOREP=1 $SD" ;; x1) echo "$HK ASTRAL_Q4_TMAX=1024 ASTRAL_Q4_ATTN_MMA=1 ASTRAL_Q4_P1_ROUTER=1 ASTRAL_Q4_IDX_MMA=1 ASTRAL_GDN_R8=1 ASTRAL_Q4_GEMM_L=1 ASTRAL_Q4_MOE_NOREP=1 $SD" ;; x2) echo "$HK ASTRAL_Q4_TMAX=1024 ASTRAL_Q4_ATTN_MMA=1 ASTRAL_Q4_HC_MMA=1 ASTRAL_Q4_IDX_MMA=1 ASTRAL_GDN_R8=1 ASTRAL_Q4_GEMM_L=1 ASTRAL_Q4_MOE_NOREP=1 $SD" ;; x3) echo "$HK ASTRAL_Q4_TMAX=1024 ASTRAL_Q4_ATTN_MMA=1 ASTRAL_Q4_HC_MMA=1 ASTRAL_Q4_P1_ROUTER=1 ASTRAL_GDN_R8=1 ASTRAL_Q4_GEMM_L=1 ASTRAL_Q4_MOE_NOREP=1 $SD" ;; x4) echo "$HK ASTRAL_Q4_TMAX=1024 ASTRAL_Q4_ATTN_MMA=1 ASTRAL_Q4_HC_MMA=1 ASTRAL_Q4_P1_ROUTER=1 ASTRAL_Q4_IDX_MMA=1 ASTRAL_Q4_GEMM_L=1 ASTRAL_Q4_MOE_NOREP=1 $SD" ;; x5) echo "$HK ASTRAL_Q4_TMAX=1024 ASTRAL_Q4_ATTN_MMA=1 ASTRAL_Q4_HC_MMA=1 ASTRAL_Q4_P1_ROUTER=1 ASTRAL_Q4_IDX_MMA=1 ASTRAL_GDN_R8=1 ASTRAL_Q4_MOE_NOREP=1 $SD" ;; x6) echo "$HK ASTRAL_Q4_TMAX=1024 ASTRAL_Q4_ATTN_MMA=1 ASTRAL_Q4_HC_MMA=1 ASTRAL_Q4_P1_ROUTER=1 ASTRAL_Q4_IDX_MMA=1 ASTRAL_GDN_R8=1 ASTRAL_Q4_GEMM_L=1 $SD" ;; m2n) echo "$HK ASTRAL_Q4_TMAX=2048 $OP $SD" ;; m2f) echo "$HK ASTRAL_Q4_TMAX=2048 $OP ASTRAL_Q4_HC_FUSE=1 $SD" ;; p2f) echo "$HK ASTRAL_Q4_TMAX=2048 $OP ASTRAL_Q4_HC_FUSE=1" ;; esac; }
run() {  # tag, stem, arm, astral words...
  local tag=$1 stem=$2 a=$3 used S c; shift 3
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return; }
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  env $(armenv "$a") timeout 5400 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(grep -E '^qwen4-spec|^xm-score|cases passed|rror' "$Q/$stem.log" | tail -1 | cut -c1-200)"
  g "$stem"
}
g before
for r in 1 2 3; do for a in h7 o1 x0 x1 x2 x3 x4 x5 x6; do
  run "S a3 $a $r" "S_a3_${a}_$r" $a qwen4-spec "$M" "$D" "$Q/S_a3_${a}_$r" --n 192 --tmax 1024 @"$QG/a3.ids"
done; done
for a in m2n m2f; do run "L $a" "L_$a" $a qwen4-spec "$M" "$D" "$Q/L_$a" --n 256 --capacity 206848 --tmax 2048 @"$QG/doc_204800.ids"; done
for r in 1 2; do run "T p2f $r" "T_p2f_$r" p2f qwen4-spec "$M" none "$Q/T_p2f_$r" --n 2 --capacity 206848 --tmax 2048 @"$QG/doc_204800.ids"; done
g after
python3 -IB - "$Q" > "$Q/diag.txt" 2>&1 <<'PY'
import json, os, sys, statistics as S
q = sys.argv[1]; d = os.path.join(os.path.dirname(q), "p2_gate")
def load(p):
    try: return json.load(open(p))
    except (OSError, ValueError): return None
names = ["h7", "o1"] + ["x%d" % i for i in range(7)]
opts = "Q4_ATTN_MMA Q4_HC_MMA Q4_P1_ROUTER Q4_IDX_MMA GDN_R8 Q4_GEMM_L Q4_MOE_NOREP".split()
for a in names:
    v = [load(os.path.join(q, "S_a3_%s_%d.json" % (a, r))) for r in (1, 2, 3)]
    ms = [j["spec"]["decode_ms"] / (len(j["spec"]["tokens"]) - 1) for j in v if j]
    lab = a if a[0] != "x" else "o1 - " + opts[int(a[1:])]
    print("S a3 %-22s %s median %.3f" % (lab, " ".join("%.3f" % x for x in ms), S.median(ms) if ms else -1))
lt = load(os.path.join(d, "Lt_204800.json"))
for a in ("m2n", "m2f"):
    j = load(os.path.join(q, "L_%s.json" % a))
    if not j: print("L", a, "missing"); continue
    u = {x["mark"]: x["used"] for x in j["memory"]["used"]}
    print("L %s free at end %.1f MiB, session %.0f MiB, draft %.0f MiB, plain tokens vs P2 Lt %s, spec equal %s" % (a, (j["memory"]["total"] - u["end"]) / 2**20, (u["session"] - u["weights"]) / 2**20, (u["draft"] - u["session"]) / 2**20, "equal" if lt and j["plain"]["tokens"] == lt["plain"]["tokens"] else "different", j["spec"]["tokens"] == j["plain"]["tokens"][:len(j["spec"]["tokens"])]))
v = [load(os.path.join(q, "T_p2f_%d.json" % r)) for r in (1, 2)]
print("T doc_204800 p2f prefill ms", " ".join("%.0f" % j["plain"]["prefill_ms"] for j in v if j))
PY
log "diag: $(tr '\n' '|' < "$Q/diag.txt")"
log "DIAG_DONE"
