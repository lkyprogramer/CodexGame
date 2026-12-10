#!/usr/bin/env bash
# Q4-21 step 30 smoke (exploration only, no verdict): ASTRAL_Q4_SCRATCH_ALIAS=1 (GDN / QSA / MoE scratch share memory) on h11b.
# Plain 204,800 / 32,768 x2 at tmax 2048 without and with the alias and at tmax 4096 with it (prefill hash and tokens must match),
# then L 204,800 spec with the draft for each arm: free memory at the end and the nvidia-smi peak (the G6 quantities).
# usage (from $LAB): (setsid bash scratch/q4_s8n_smoke.sh <package commit> <F commit, full> <bundle, absolute> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/s8n_smoke"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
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
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" > /dev/null; log "page cache: read in $(( $(date +%s) - t0 )) s"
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
  env $xe timeout 3600 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(grep -E '^qwen4-spec|rror' "$Q/$stem.log" | tail -1 | cut -c1-200)"
  g "$stem"
}
g before
timeout 900 "$F" selftest > "$Q/K.log" 2>&1; log "selftest rc=$?: $(grep -E 'cases passed' "$Q/K.log" | tail -1)"
grep -E '^FAIL' "$Q/K.log" | head -5 | cut -c1-260 >> "$Q/STATUS"
H11="$H9 $S8 ASTRAL_Q4_ATTN_NS=4 ASTRAL_Q4_SWQ8=1"
SD="ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_DRAFT_FLOOR=0.35"
D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
for r in 1 2; do for a in base a2 a4; do for n in doc_32768 doc_204800; do
  case $a in base) x="" ; tm=2048 ;; a2) x="ASTRAL_Q4_SCRATCH_ALIAS=1" ; tm=2048 ;; a4) x="ASTRAL_Q4_SCRATCH_ALIAS=1" ; tm=4096 ;; esac
  run "P $n $a $r" "P_${n}_${a}_$r" "$H11 $x ASTRAL_Q4_TMAX=$tm ASTRAL_SPEC_HASH=1" qwen4-spec "$M" none "$Q/P_${n}_${a}_$r" --n 64 --capacity 206848 --tmax $tm @"$QG/$n.ids"
done; done; done
for a in base a2 a4; do
  case $a in base) x="" ; tm=2048 ;; a2) x="ASTRAL_Q4_SCRATCH_ALIAS=1" ; tm=2048 ;; a4) x="ASTRAL_Q4_SCRATCH_ALIAS=1" ; tm=4096 ;; esac
  run "L 204800 $a" "L_$a" "$H11 $SD $x ASTRAL_Q4_TMAX=$tm ASTRAL_SPEC_HASH=1" qwen4-spec "$M" "$D" "$Q/L_$a" --n 256 --capacity 206848 --tmax $tm @"$QG/doc_204800.ids"
done
g after
python3 -IB - "$Q" > "$Q/cmp.txt" 2>&1 <<'PY'
import json, os, sys
q = sys.argv[1]
def ld(s, k="plain"):
    try: return json.load(open(os.path.join(q, s + ".json")))[k]
    except (OSError, ValueError, KeyError): return None
for r in (1, 2):
    for n in ("doc_32768", "doc_204800"):
        o = ld("P_%s_base_%d" % (n, r))
        for a in ("a2", "a4"):
            w = ld("P_%s_%s_%d" % (n, a, r))
            if not (o and w): print(n, r, a, "MISSING"); continue
            print("%-10s r%d %-2s base %8.0f arm %8.0f (%+.1f%%) hash %s tokens %s" % (n, r, a, o["prefill_ms"], w["prefill_ms"], (w["prefill_ms"] / o["prefill_ms"] - 1) * 100,
                  "SAME" if w["prefill_hash"] == o["prefill_hash"] else "DIFF", "EQUAL" if w["tokens"] == o["tokens"] else "DIFF"))
for a in ("base", "a2", "a4"):
    try:
        j = json.load(open(os.path.join(q, "L_%s.json" % a)))
        fe = (j["memory"]["total"] - {x["mark"]: x["used"] for x in j["memory"]["used"]}["end"]) / 2**20
        pk = max(int(x) for x in open(os.path.join(q, "L_%s.mem" % a)) if x.strip().isdigit())
        print("L 204800 %-4s free at end %.1f MiB, whole-run minimum %d MiB, spec prefill %.0f ms, tokens %d, equal to plain %s" % (a, fe, 24564 - pk, j["spec"]["prefill_ms"], len(j["spec"]["tokens"]), j["spec"]["equal_to_plain"]))
    except (OSError, ValueError, KeyError) as e: print("L", a, "MISSING", e)
PY
log "SMOKE_DONE"
