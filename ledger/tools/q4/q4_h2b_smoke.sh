#!/usr/bin/env bash
# Q4-17Q H2b smoke (exploration only, no verdict; v3.0.252). F = fork $2 (9cc7ea3): step 1 grouped / sorted IQ expert kernels
# with astral_gemv_iq*'s bits (C0 against H2a; run with ASTRAL_Q4_IQ_MMA=0), step 2 IQ experts on tensor cores under P1 (C1). Waits (up to 8 h) for the H2a quality pilot (scratch/q4_h2a_q.sh). Then non-timed
# q4_precheck.sh of scratch/q4r_h2a.bundle, the release build, the qwen4 model tests; on the GPU (guard before and after each):
#   K    selftest (q4_iq_cases now also: sorted == ids bits)
#   C1 / C2   step 1 (IQ_MMA=0) H-S a1 --n 64 and 65,536 tmax 1024 --n 16: tokens equal to h2a_check's G1 / G2 (C0); prefill
#   M1 / M2 / M3  step 2 (default) H-S a1, 65,536 and 204,800 at tmax 1024: prefill, decode
#   E    step 2 E1 (xm-score, arm k + H-S): against the H2a pilot's E_hs (C1 size) and M2a's E_k (R0)
#   AB   the M4-E smoke's S / L slowdown (against B2 + D, not seen in its T runs): kad L 204,800 --n 256 and S a1 --n 192 with
#        the B2 + D binary (c75c50c) and with F (R0 experts; F holds M4-E), back to back
# usage (from $LAB): (setsid bash scratch/q4_h2b_smoke.sh <package commit> <F commit, full> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/h2b_smoke"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; FB="$LAB/runs/q4/bin/astral-q4-c75c50cf"; H="$LAB/runs/q4/h2a_check"
QG="$LAB/runs/queue_20261207g"; R="$LAB/runs/q4/q417f_smoke"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
log "package $PC; F $FC; waiting for the H2a quality pilot"
for _ in $(seq 1 960); do pgrep -f "scratch/q4_h2a_[q].sh" > /dev/null || break; sleep 30; done
pgrep -f "scratch/q4_h2a_[q].sh" > /dev/null && { log "the quality pilot is still running"; exit 1; }
grep -q "guard rc=3" "$LAB/runs/q4/h2a_q/STATUS" 2>/dev/null && { log "the quality pilot stopped on the guard"; exit 3; }
bash scratch/q4_precheck.sh "$LAB/scratch/q4r_h2b2.bundle" "$FC" "$Q/precheck" > "$Q/precheck.out" 2>&1
log "precheck rc=$?: $(grep -E '^(fmt|clippy|diag)' "$Q/precheck/precheck.txt" 2>/dev/null | tr '\n' ' ')"
bash scratch/safe_io.sh || { log "timing phase: not building"; exit 1; }
B() { CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" \
      CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" nice -n 19 "$@"; }
( cd src/q4m0 && [ "$(git rev-parse HEAD)" = "$FC" ] && B cargo build --release -j 2 -p astral-cli > "$Q/build.log" 2>&1 \
    && cp -p "$LAB/build/q4m0-target/release/astral" "$F" ) || { log "build failed (build.log)"; exit 1; }
log "built $(sha256sum "$F" | cut -c1-16)"
( cd src/q4m0 && B cargo test --release -j 2 -p astral-model --lib qwen4:: > "$Q/test_model.log" 2>&1 ); log "T qwen4 model rc=$?: $(grep -E '^test result' "$Q/test_model.log" | tail -1)"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" > /dev/null; log "page cache: read in $(( $(date +%s) - t0 )) s"
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX ASTRAL_Q4_PROFILE ASTRAL_Q4_DENSE_KEEP ASTRAL_Q4_ARENA ASTRAL_Q4_DRAFT ASTRAL_SPEC_LOG ASTRAL_SAMPLE ASTRAL_Q4_IDX_ROWS ASTRAL_Q4_SPARSE_G ASTRAL_GDN_TWOPASS ASTRAL_Q4_DENSE_MMA ASTRAL_Q4_PLE_READERS ASTRAL_Q4_EXPERTS_GGUF
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
K="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_ARENA=1"
run() {  # tag, stem, binary, arm (none | ka | kad | hs), astral words...
  local tag=$1 stem=$2 bin=$3 arm=$4 used S c e; shift 4
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return; }
  case $arm in ka) e="$K" ;; kad) e="$K ASTRAL_Q4_DRAFT=q8" ;; hs) e="$K ASTRAL_Q4_EXPERTS_GGUF=$IQ" ;; hs0) e="$K ASTRAL_Q4_EXPERTS_GGUF=$IQ ASTRAL_Q4_IQ_MMA=0" ;;
    hsk) e="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_EXPERTS_GGUF=$IQ" ;; *) e="" ;; esac
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  env $e timeout 3600 "$bin" "$@" > "$Q/$stem.log" 2>&1; c=$?
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(grep -E '^qwen4-spec|cases passed|rror' "$Q/$stem.log" | tail -1 | cut -c1-220)"
  g "$stem"
}
g before
run "K selftest" K "$F" none selftest
log "K iq: $(grep -c '^PASS.*astral_gemv_iq' "$Q/K.log") PASS, $(grep -c '^FAIL' "$Q/K.log") FAIL in all"
run "C1 step 1 a1" C1_a1 "$F" hs0 qwen4-spec "$M" none "$Q/C1_a1" --n 64 @"$QG/a1.ids"
run "C2 step 1 65536" C2_65536 "$F" hs0 qwen4-spec "$M" none "$Q/C2_65536" --n 16 --capacity 67584 --tmax 1024 @"$R/doc_65536.ids"
run "M1 step 2 a1" M1_a1 "$F" hs qwen4-spec "$M" none "$Q/M1_a1" --n 64 @"$QG/a1.ids"
run "M2 step 2 65536" M2_65536 "$F" hs qwen4-spec "$M" none "$Q/M2_65536" --n 64 --capacity 67584 --tmax 1024 @"$R/doc_65536.ids"
run "M3 step 2 204800" M3_204800 "$F" hs qwen4-spec "$M" none "$Q/M3_204800" --n 64 --capacity 206848 --tmax 1024 @"$QG/doc_204800.ids"
E7="$LAB/runs/queue_20261207e"; PY="$LAB/venv/bin/python"
( export ASTRAL_Q4_PROFILE=P0 XM_ENGINE=astral XM_MODEL=qwen4-35b-a3b/radixark-nvfp4 XM_PROFILE=qwen4/astral/P0 XM_MODEL_ID=qwen4-35b-a3b/radixark-nvfp4 \
    XM_ENGINE_COMMIT="$FC" XM_BINARY_SHA256="$(sha256sum "$F" | cut -d' ' -f1)" \
    XM_ASSET_SHA256=b3251d9a02dbf8b02fafffc9debc92ee461a46841d4d5330f7834834cdd9aedf \
    XM_TOKENIZER_SHA256=acfb8b5f1aefe5b6705cb33f4bd82e0525efcd6c26658f26a15397696983262e
  run "E step 2" E_hsm "$F" hsk xm-score "$M" "$E7/e1.jobs.jsonl" "$Q/E_hsm.jsonl" )
for p in "$LAB/runs/q4/h2a_q/E_hs.jsonl E_vs_h2a" "$E7/E_k.jsonl E_vs_r0k"; do
  set -- $p; nice -n 19 "$PY" -I scratch/q4_nll_compare.py "$1" "$Q/E_hsm.jsonl" > "$Q/cmp_$2.json" 2> "$Q/cmp_$2.err"; log "cmp $2 rc=$?"
done
run "AB L bd" AB_L_bd "$FB" kad qwen4-spec "$M" "$D" "$Q/AB_L_bd" --n 256 --capacity 206848 @"$QG/doc_204800.ids"
run "AB L new" AB_L_new "$F" kad qwen4-spec "$M" "$D" "$Q/AB_L_new" --n 256 --capacity 206848 @"$QG/doc_204800.ids"
run "AB S bd" AB_S_bd "$FB" kad qwen4-spec "$M" "$D" "$Q/AB_S_bd" --n 192 @"$QG/a1.ids"
run "AB S new" AB_S_new "$F" kad qwen4-spec "$M" "$D" "$Q/AB_S_new" --n 192 @"$QG/a1.ids"
g after
python3 -IB - "$Q" "$H" > "$Q/cmp.txt" 2>&1 <<'PY'
import json, os, sys
q, h = sys.argv[1:3]
def load(p):
    try: return json.load(open(p))
    except (OSError, ValueError): return None
for s in ("E_vs_h2a", "E_vs_r0k"):
    j = load(os.path.join(q, "cmp_%s.json" % s))
    if j is None or j.get("errors"): print(s, "MISSING or errors"); continue
    r = j["result"]
    print(s, "items %d pooled %.5f ci95 %.5f..%.5f" % (r["items"], r["pooled_ratio"], r["pooled_ci95"][0], r["pooled_ci95"][1]), {g: round(v["ratio"], 4) for g, v in r["groups"].items()})
for new, old in (("C1_a1", "G1_a1"), ("C2_65536", "G2_65536"), ("M1_a1", "G1_a1"), ("M2_65536", None), ("M3_204800", None)):
    a, b = load(os.path.join(q, new + ".json")), load(os.path.join(h, old + ".json")) if old else None
    if a is None: print(new, "MISSING"); continue
    p = a["plain"]
    s = "prefill_s %.2f decode_ms %.3f" % (p["prefill_ms"] / 1e3, p["decode_ms"] / max(p["steps"], 1))
    if b: s += " | H2a prefill_s %.2f decode_ms %.3f tokens %s" % (b["plain"]["prefill_ms"] / 1e3, b["plain"]["decode_ms"] / max(b["plain"]["steps"], 1), "EQUAL" if p["tokens"] == b["plain"]["tokens"] else "DIFFER")
    print(new, s)
for s in ("AB_L", "AB_S"):
    for v in ("bd", "new"):
        j = load(os.path.join(q, "%s_%s.json" % (s, v)))
        if j is None: print(s, v, "MISSING"); continue
        pl, sp = j["plain"], j["spec"]
        print(s, v, "prefill_s %.2f plain_ms %.3f spec_ms %.3f rounds %d" % (pl["prefill_ms"] / 1e3, pl["decode_ms"] / max(pl["steps"], 1), sp["decode_ms"] / (len(sp["tokens"]) - 1), len(sp["rounds"])))
PY
log "cmp: $(tr '\n' '|' < "$Q/cmp.txt" | cut -c1-700)"
log "SMOKE_DONE"
