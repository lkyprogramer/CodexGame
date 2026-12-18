#!/usr/bin/env bash
# Q4-21 step 17 smoke (exploration only, no verdict): ASTRAL_Q4_DENSE_S8=1 (Q8_0 prefill GEMMs of >= 256 rows and >= 1024 outputs
# on int8 mma, activations quantised per 32 values; P0's int8 bits) on top of h9b: selftest (q8_s8_l cases bit for bit vs the P0
# int8 mma; q4_topk2 cases equal to idx_topk; q4_iq_s8 vs its reference), prefill ms at 32,768 / 204,800 x2 (h9b vs h9b + DENSE_S8 / + IQ_S8 / + TOPK2, spec + arena; TOPK2 must keep the prefill hash and tokens), then E1 / N with DENSE_S8 + IQ_S8 together against E_k / N_k.
# Waits for runs/q4/p3_gate to end (P3_DONE) before it builds.
# usage (from $LAB): (setsid bash scratch/q4_s8_smoke.sh <package commit> <F commit, full> <bundle, absolute> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/s8_smoke"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}; BU=${3:?bundle}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
QG="$LAB/runs/queue_20261207g"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
log "package $PC; F $FC; waiting for p3_gate"
while ! grep -q P3_DONE "$LAB/runs/q4/p3_gate/STATUS" 2>/dev/null; do sleep 60; done
sleep 30
log "p3_gate done; starting"
git -C src/astral fetch -q "$BU" +q4-m0:refs/heads/q4-m0; sleep 2
bash scratch/q4_precheck.sh "$BU" "$FC" "$Q/precheck" > "$Q/precheck.out" 2>&1
log "precheck rc=$?: $(grep -E '^(fmt|clippy|diag)' "$Q/precheck/precheck.txt" 2>/dev/null | tr '\n' ' ')"
bash scratch/safe_io.sh || { log "timing phase: not building"; exit 1; }
B() { CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" \
      CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" nice -n 19 "$@"; }
( cd src/q4m0 && [ "$(git rev-parse HEAD)" = "$FC" ] && B cargo build --release -j 2 -p astral-cli > "$Q/build.log" 2>&1 \
    && cp -p "$LAB/build/q4m0-target/release/astral" "$F" ) || { log "build failed (build.log)"; exit 1; }
log "built $(sha256sum "$F" | cut -c1-16)"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" > /dev/null; log "page cache: read in $(( $(date +%s) - t0 )) s"
export CUDA_MODULE_LOADING=EAGER
for v in $(compgen -v ASTRAL_); do unset "$v"; done
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
HK="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_EXPERTS_GGUF=$IQ ASTRAL_Q4_DENSE_MMA=f16 ASTRAL_Q8_WARP_ROWS=4 ASTRAL_Q4_AHEAD=16 ASTRAL_Q4_AHEAD_V=0 ASTRAL_Q4_FAST_SMALL=1 ASTRAL_Q4_AHEAD_UP=1 ASTRAL_Q4_GRAPH=2"
H9="$HK ASTRAL_Q4_TMAX=2048 ASTRAL_Q4_ATTN_MMA=1 ASTRAL_Q4_HC_MMA=1 ASTRAL_Q4_P1_ROUTER=1 ASTRAL_Q4_IDX_MMA=1 ASTRAL_GDN_R8=1 ASTRAL_Q4_GEMM_L=1 ASTRAL_Q4_MOE_NOREP=1 ASTRAL_Q4_HC_FUSE=1 ASTRAL_Q4_BF16_L=1 ASTRAL_Q4_HC_IRMS=1 ASTRAL_Q4_PF_OVERLAP=1"
SD="ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_DRAFT_FLOOR=0.35"
run() {  # tag, stem, extra env, astral words...
  local tag=$1 stem=$2 xe=$3 used c; shift 3
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return; }
  env $xe timeout 3600 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
  log "$tag rc=$c: $(grep -E '^qwen4-spec|rror|cases passed' "$Q/$stem.log" | tail -1 | cut -c1-200)"
  g "$stem"
}
g before
run "selftest" K "ASTRAL_Q4_DENSE=q8" selftest
grep -E 'astral_gemm_q8_0_s8_l|astral_q4_idx_topk2|astral_gemm_iq3_s_s8' "$Q/K.log" | cut -c1-220 >> "$Q/STATUS"
grep -qE '(astral_gemm_q8_0_s8_l|astral_q4_idx_topk2|astral_gemm_iq3_s_s8).*FAIL' "$Q/K.log" && { log "s8 selftest FAIL: stopping"; exit 1; }
for r in 1 2; do for a in old new iq tk; do for f in "$QG/doc_32768.ids" "$QG/doc_204800.ids"; do
  n=$(basename "$f" .ids); x="$H9 $SD ASTRAL_SPEC_HASH=1"; [ $a = new ] && x="$x ASTRAL_Q4_DENSE_S8=1"; [ $a = tk ] && x="$x ASTRAL_Q4_TOPK2=1"; [ $a = iq ] && x="$x ASTRAL_Q4_IQ_S8=1"
  run "P $n $a $r" "P_${n}_${a}_$r" "$x" qwen4-spec "$M" none "$Q/P_${n}_${a}_$r" --n 64 --capacity 206848 --tmax 2048 @"$f"
done; done; done
E7="$LAB/runs/queue_20261207e"; PY="$LAB/venv/bin/python"
( export ASTRAL_Q4_PROFILE=P0 XM_ENGINE=astral XM_MODEL=qwen4-35b-a3b/radixark-nvfp4 XM_PROFILE=qwen4/astral/P0 XM_MODEL_ID=qwen4-35b-a3b/radixark-nvfp4 \
    XM_ENGINE_COMMIT="$FC" XM_BINARY_SHA256="$(sha256sum "$F" | cut -d' ' -f1)" \
    XM_ASSET_SHA256=b3251d9a02dbf8b02fafffc9debc92ee461a46841d4d5330f7834834cdd9aedf \
    XM_TOKENIZER_SHA256=acfb8b5f1aefe5b6705cb33f4bd82e0525efcd6c26658f26a15397696983262e
  run "E1 new" E_new "$H9 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_DRAFT_FLOOR=0.35 ASTRAL_Q4_DENSE_S8=1 ASTRAL_Q4_IQ_S8=1" xm-score "$M" "$E7/e1.jobs.jsonl" "$Q/E_new.jsonl"
  run "N new" N_new "$H9 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_DRAFT_FLOOR=0.35 ASTRAL_Q4_DENSE_S8=1 ASTRAL_Q4_IQ_S8=1" xm-score "$M" "$E7/lb.jsonl" "$Q/N_new.jsonl" )
for p in "E_k E_new" "N_k N_new"; do
  set -- $p; nice -n 19 "$PY" -I scratch/q4_nll_compare.py "$E7/$1.jsonl" "$Q/$2.jsonl" > "$Q/cmp_$2.json" 2> "$Q/cmp_$2.err"
  log "cmp $2: $(python3 -c 'import json,sys; r=json.load(open(sys.argv[1]))["result"]; print("pooled %.5f upper %.5f groups max %.5f" % (r["pooled_ratio"], r["pooled_ci95"][1], max(v["ratio"] for v in r["groups"].values())))' "$Q/cmp_$2.json" 2>&1)"
done
g after
python3 -IB - "$Q" > "$Q/cmp.txt" 2>&1 <<'PY'
import json, os, sys
q = sys.argv[1]
def ld(s):
    try: return json.load(open(os.path.join(q, s + ".json")))["plain"]
    except (OSError, ValueError, KeyError): return None
for r in (1, 2):
    for n in ("doc_32768", "doc_204800"):
      for arm in ("new", "iq", "tk"):
        o, w = ld("P_%s_old_%d" % (n, r)), ld("P_%s_%s_%d" % (n, arm, r))
        if not (o and w): print(n, r, arm, "MISSING"); continue
        print("%-10s r%d %-3s old %8.0f new %8.0f (%+.1f%%) hash %s tokens %s" % (n, r, arm, o["prefill_ms"], w["prefill_ms"], (w["prefill_ms"] / o["prefill_ms"] - 1) * 100,
                "SAME" if w["prefill_hash"] == o["prefill_hash"] else "DIFF", "EQUAL" if w["tokens"] == o["tokens"] else "DIFF (%d of %d equal)" % (sum(a == b for a, b in zip(w["tokens"], o["tokens"])), len(o["tokens"]))))
PY
log "SMOKE_DONE"
