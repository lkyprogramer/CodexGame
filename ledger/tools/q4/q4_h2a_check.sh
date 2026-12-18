#!/usr/bin/env bash
# Q4-17Q H2a check (exploration only, no verdict; v3.0.251). F = fork $2 (e420ec6: IQ expert GEMV + ASTRAL_Q4_EXPERTS_GGUF on
# 140edbe / 000c3ae / a0cbc3d). Waits (up to 12 h) until the M4-E smoke (scratch/q4_m4e_smoke.sh) has ended. Then non-timed
# q4_precheck.sh of scratch/q4r_h2a.bundle, the release build, unit tests (astral-quant: IQ decoders bit-exact to llama.cpp;
# astral-loader; astral-model qwen4::), and on the GPU (one job at a time, guard before and after each):
#   K   astral selftest (all cases; q4_iq_cases: six IQ types at the expert shapes vs astral_quant::iq, grouped / 1-slot bits)
#   G0  R0 (NVFP4 experts) ka plain, a1.ids --n 64: the reference tokens of this binary
#   G1  ka + ASTRAL_Q4_EXPERTS_GGUF=IQ3_S shard 1 (H-S), same: loads, weight bytes, tokens vs G0
#   G2  H-S, 65,536 tmax 1024 --n 16: prefill / decode cost of the generic IQ GEMV (the H2b baseline)
# usage (from $LAB): (setsid bash scratch/q4_h2a_check.sh <package commit> <F commit, full> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/h2a_check"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; QG="$LAB/runs/queue_20261207g"; R="$LAB/runs/q4/q417f_smoke"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
log "package $PC; F $FC; waiting for the M4-E smoke"
for _ in $(seq 1 1440); do pgrep -f "scratch/q4_m4e_smok[e].sh" > /dev/null || pgrep -f "scratch/q4_qm_f[0].sh" > /dev/null || break; sleep 30; done
pgrep -f "scratch/q4_m4e_smok[e].sh|scratch/q4_qm_f[0].sh" > /dev/null && { log "the smoke is still running"; exit 1; }
grep -q "guard rc=3" "$LAB/runs/q4/m4e_smoke/STATUS" 2>/dev/null && { log "the M4-E smoke stopped on the guard"; exit 3; }
bash scratch/q4_precheck.sh "$LAB/scratch/q4r_h2a.bundle" "$FC" "$Q/precheck" > "$Q/precheck.out" 2>&1
log "precheck rc=$?: $(grep -E '^(fmt|clippy|diag)' "$Q/precheck/precheck.txt" 2>/dev/null | tr '\n' ' ')"
bash scratch/safe_io.sh || { log "timing phase: not building"; exit 1; }
B() { CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" \
      CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" nice -n 19 "$@"; }
( cd src/q4m0 && [ "$(git rev-parse HEAD)" = "$FC" ] && B cargo build --release -j 2 -p astral-cli > "$Q/build.log" 2>&1 \
    && cp -p "$LAB/build/q4m0-target/release/astral" "$F" ) || { log "build failed (build.log)"; exit 1; }
log "built $(sha256sum "$F" | cut -c1-16)"
for c in astral-quant astral-loader; do
  ( cd src/q4m0 && B cargo test --release -j 2 -p $c --lib > "$Q/test_$c.log" 2>&1 ); log "T $c rc=$?: $(grep -E '^test result' "$Q/test_$c.log" | tail -1)"
done
( cd src/q4m0 && B cargo test --release -j 2 -p astral-model --lib qwen4:: > "$Q/test_model.log" 2>&1 ); log "T qwen4 model rc=$?: $(grep -E '^test result' "$Q/test_model.log" | tail -1)"
[ -f "$IQ" ] || { log "no $IQ"; exit 1; }
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" > /dev/null; log "page cache: read in $(( $(date +%s) - t0 )) s"
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX ASTRAL_Q4_PROFILE ASTRAL_Q4_DENSE_KEEP ASTRAL_Q4_ARENA ASTRAL_Q4_DRAFT ASTRAL_SPEC_LOG ASTRAL_SAMPLE ASTRAL_Q4_IDX_ROWS ASTRAL_Q4_SPARSE_G ASTRAL_GDN_TWOPASS ASTRAL_Q4_DENSE_MMA ASTRAL_Q4_PLE_READERS ASTRAL_Q4_EXPERTS_GGUF
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
K="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_ARENA=1"
run() {  # tag, file stem, arm (none | ka | hs), astral words...
  local tag=$1 stem=$2 arm=$3 used S c e; shift 3
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return; }
  case $arm in ka) e="$K" ;; hs) e="$K ASTRAL_Q4_EXPERTS_GGUF=$IQ" ;; *) e="" ;; esac
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  env $e timeout 3600 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(grep -E '^qwen4-spec|cases passed|rror' "$Q/$stem.log" | tail -2 | tr '\n' ' ' | cut -c1-300)"
  g "$stem"
}
g before
run "K selftest" K none selftest
log "K iq: $(grep -c '^PASS.*astral_gemv_iq' "$Q/K.log") PASS, $(grep -c '^FAIL' "$Q/K.log") FAIL in all"
run "G0 R0 a1" G0_a1 ka qwen4-spec "$M" none "$Q/G0_a1" --n 64 @"$QG/a1.ids"
run "G1 H-S IQ3_S a1" G1_a1 hs qwen4-spec "$M" none "$Q/G1_a1" --n 64 @"$QG/a1.ids"
run "G2 H-S IQ3_S 65536 tmax 1024" G2_65536 hs qwen4-spec "$M" none "$Q/G2_65536" --n 16 --capacity 67584 --tmax 1024 @"$R/doc_65536.ids"
g after
python3 -IB - "$Q" > "$Q/cmp.txt" 2>&1 <<'PY'
import json, os, sys
q = sys.argv[1]
def load(p):
    try: return json.load(open(p))
    except Exception: return None
a, b, c = (load(os.path.join(q, s + ".json")) for s in ("G0_a1", "G1_a1", "G2_65536"))
for name, j in (("G0", a), ("G1", b), ("G2", c)):
    if j is None: print(name, "MISSING"); continue
    m = j.get("memory", {})
    p = j["plain"]
    print(name, "experts", j.get("experts"), "weight_bytes", m.get("weight_bytes"), "prefill_ms %.1f" % p["prefill_ms"],
          "decode_ms/step %.3f" % (p["decode_ms"] / max(p["steps"], 1)), "tokens", len(p["tokens"]))
if a and b:
    ta, tb = a["plain"]["tokens"], b["plain"]["tokens"]
    k = next((i for i, (x, y) in enumerate(zip(ta, tb)) if x != y), min(len(ta), len(tb)))
    print("G1 vs G0: common prefix", k, "of", min(len(ta), len(tb)), "tokens; equal", sum(x == y for x, y in zip(ta, tb)))
PY
log "cmp: $(tr '\n' '|' < "$Q/cmp.txt" | cut -c1-600)"
log "H2A_DONE"
