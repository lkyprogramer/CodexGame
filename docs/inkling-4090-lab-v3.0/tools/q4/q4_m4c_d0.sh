#!/usr/bin/env bash
# M4-C D0 (exploration only, no verdict; v3.0.247): dense Q8_0 GEMM on f16 mma (ASTRAL_Q4_DENSE_MMA=f16) against TF32.
# F = fork $2 (c1ab288: M4-C on c75c50c, the B2 + D smoke's fork; M4-C is opt-in, so the default path is that fork's).
# M4-C is lossy (activations rounded to f16 instead of TF32, the mma's internal sums), so this D0 only looks:
#   K    selftest (new: astral_gemm_q8_0_f16 against an f16-operand reference, against TF32, launch invariance)
#   N0   M2a's long-document NLL jobs (5 bins to 126,976) with arm k (TF32): identical to M2a's N_k item for item, so
#        M2a's E_k / N_k / N200_k stand as the TF32 reference for this binary
#   E16  E1, 283 items, arm k + f16: against M2a's E_k (q4_nll_compare.py: per group, pooled, bootstrap 95%)
#   N16  the long-document bins with f16, against M2a's N_k; N200 the 200,704 bin, against M2a's N200_k
#   T16  plain, ka + f16, --n 64, tmax 1024: 65,536 and 204,800; prefill and tokens against the B2 + D smoke's T (TF32)
#   P    nsys, ka + f16, 65,536 at tmax 1024, --n 2 (kern_65536_t1024 csv)
# Waits (up to 6 h) until the B2 + D smoke has ended; stops if it stopped on guard rc=3. Then as there: non-timed
# q4_precheck.sh, the release build of F from scratch/q4r_c.bundle, the qwen4 model tests; one GPU job at a time, guard
# before and after each, nvidia-smi memory every 100 ms, CUDA_MODULE_LOADING=EAGER, other ASTRAL_ switches unset.
# k = P1 + dense Q8_0 + FP8 K / V (M2a's arm; xm-score with M2a's provenance fields); ka = k + arena.
# usage (from $LAB): (setsid bash scratch/q4_m4c_d0.sh <package commit> <F commit, full> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/m4c_d0"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; QG="$LAB/runs/queue_20261207g"; R="$LAB/runs/q4/q417f_smoke"; BD="$LAB/runs/q4/m4bd_smoke"; E7="$LAB/runs/queue_20261207e"; PY="$LAB/venv/bin/python"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
cd "$LAB" || exit 1
log "package $PC; F $FC; waiting for the B2 + D smoke"
for _ in $(seq 1 720); do pgrep -f "scratch/q4_m4bd_smoke.sh" > /dev/null || break; sleep 30; done
pgrep -f "scratch/q4_m4bd_smoke.sh" > /dev/null && { log "the B2 + D smoke is still running"; exit 1; }
grep -q "guard rc=3" "$BD/STATUS" 2>/dev/null && { log "the B2 + D smoke stopped on guard rc=3"; exit 3; }
log "B2 + D smoke: $(tail -1 "$BD/STATUS" | cut -c1-120)"
grep -E "/(e1\.jobs|lb|lb200)\.jsonl$" "$E7/inputs.sha256" | sha256sum -c --quiet - || { log "M2a E1 / long-document jobs changed"; exit 1; }
bash scratch/q4_precheck.sh "$LAB/scratch/q4r_c.bundle" "$FC" "$Q/precheck" > "$Q/precheck.out" 2>&1
log "precheck rc=$?: $(grep -E '^(fmt|clippy|diag)' "$Q/precheck/precheck.txt" 2>/dev/null | tr '\n' ' ')"
bash scratch/safe_io.sh || { log "timing phase: not building"; exit 1; }
(
  export CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" \
         CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
  cd src/q4m0 && [ "$(git rev-parse HEAD)" = "$FC" ] && nice -n 19 cargo build --release -j 2 -p astral-cli > "$Q/build.log" 2>&1 \
    && cp -p "$CARGO_TARGET_DIR/release/astral" "$F"
) || { log "build failed (build.log)"; exit 1; }
log "built $(sha256sum "$F" | cut -c1-16)"
(
  export CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" \
         CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
  cd src/q4m0 && nice -n 19 cargo test --release -j 2 -p astral-model --lib qwen4:: > "$Q/test_model.log" 2>&1
); log "T qwen4 model tests rc=$?: $(grep -E '^test result' "$Q/test_model.log" | tail -1)"
for n in 8192 65536; do [ "$(wc -w < "$R/doc_$n.ids")" -eq "$n" ] || { log "doc_$n.ids has the wrong length"; exit 1; }; done
[ "$(wc -w < "$QG/doc_204800.ids")" -eq 204800 ] || { log "doc_204800.ids has the wrong length"; exit 1; }
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX ASTRAL_Q4_PROFILE ASTRAL_Q4_DENSE_KEEP ASTRAL_Q4_ARENA ASTRAL_Q4_DRAFT ASTRAL_SPEC_LOG ASTRAL_SAMPLE ASTRAL_Q4_IDX_ROWS ASTRAL_Q4_SPARSE_G ASTRAL_GDN_TWOPASS ASTRAL_Q4_DENSE_MMA
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
K="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8"
# xm-score as M2a ran it (queue 2026-12-07e): profile P0 plus the arm's switches, the same provenance fields.
export ASTRAL_Q4_PROFILE=P0 XM_ENGINE=astral XM_MODEL=qwen4-35b-a3b/radixark-nvfp4 XM_PROFILE=qwen4/astral/P0 XM_MODEL_ID=qwen4-35b-a3b/radixark-nvfp4 \
  XM_ENGINE_COMMIT="$FC" XM_BINARY_SHA256="$(sha256sum "$F" | cut -d' ' -f1)" \
  XM_ASSET_SHA256=b3251d9a02dbf8b02fafffc9debc92ee461a46841d4d5330f7834834cdd9aedf \
  XM_TOKENIZER_SHA256=acfb8b5f1aefe5b6705cb33f4bd82e0525efcd6c26658f26a15397696983262e
run() {  # tag, file stem, arm (k | k16 | ka16 | -), nsys (0 | 1), astral words...
  local tag=$1 stem=$2 arm=$3 ns=$4 used S c e; shift 4
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return; }
  case $arm in k) e="$K" ;; k16) e="$K ASTRAL_Q4_DENSE_MMA=f16" ;; ka16) e="$K ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DENSE_MMA=f16" ;; *) e="" ;; esac
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  if [ "$ns" = 1 ]; then
    env $e timeout 3600 nsys profile --trace=cuda --sample=none --cpuctxsw=none --force-overwrite true -o "$Q/$stem" "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
  else
    env $e timeout 5400 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
  fi
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(grep -E '^qwen4-spec|^xm-score|cases passed|rror' "$Q/$stem.log" | tail -1 | cut -c1-200)"
  g "$stem"
}
g before
run "K selftest" K_selftest - 0 selftest
run "N0 k" N0_k k 0 xm-score "$M" "$E7/lb.jsonl" "$Q/N0_k.jsonl"
run "E16 k16" E16_k16 k16 0 xm-score "$M" "$E7/e1.jobs.jsonl" "$Q/E16_k16.jsonl"
run "N16 k16" N16_k16 k16 0 xm-score "$M" "$E7/lb.jsonl" "$Q/N16_k16.jsonl"
run "N200 k16" N200_k16 k16 0 xm-score "$M" "$E7/lb200.jsonl" "$Q/N200_k16.jsonl"
run "T16 65536" T16_65536_t1024 ka16 0 qwen4-spec "$M" none "$Q/T16_65536_t1024" --n 64 --capacity 67584 --tmax 1024 @"$R/doc_65536.ids"
run "T16 204800" T16_204800_t1024 ka16 0 qwen4-spec "$M" none "$Q/T16_204800_t1024" --n 64 --capacity 206848 --tmax 1024 @"$QG/doc_204800.ids"
run "P 65536" P_65536_t1024 ka16 1 qwen4-spec "$M" none "$Q/P_65536_t1024" --n 2 --capacity 67584 --tmax 1024 @"$R/doc_65536.ids"
g after
nice -n 19 nsys stats --report cuda_gpu_kern_sum --format csv --output "$Q/kern_65536_t1024" "$Q/P_65536_t1024.nsys-rep" > "$Q/stats.log" 2>&1
log "nsys stats rc=$?"
for p in "N0_k N_k" "E16_k16 E_k" "N16_k16 N_k" "N200_k16 N200_k"; do
  set -- $p
  nice -n 19 "$PY" -I scratch/q4_nll_compare.py "$E7/$2.jsonl" "$Q/$1.jsonl" > "$Q/cmp_$1.json" 2> "$Q/cmp_$1.err"
  log "cmp $1 vs M2a $2 rc=$?"
done
python3 -I - "$Q" "$BD" > "$Q/cmp.txt" 2>&1 <<'PY'
import json, os, sys
q, bd = sys.argv[1:3]
def load(p):
    try:
        return json.load(open(p))
    except (OSError, ValueError):
        return None
for s in ("N0_k", "E16_k16", "N16_k16", "N200_k16"):
    j = load(os.path.join(q, "cmp_%s.json" % s))
    if j is None or j.get("errors"):
        print(s, "MISSING or errors", None if j is None else j.get("errors")); continue
    r = j["result"]
    print(s, "items %d identical %d pooled %.5f ci95 %.5f..%.5f mean|d| %.4f share>0.05 %.4f" % (
        r["items"], r["identical_items"], r["pooled_ratio"], r["pooled_ci95"][0], r["pooled_ci95"][1],
        r["mean_abs_token_delta"], r["share_tokens_delta_over_0_05"]))
    for g, v in r["groups"].items():
        print("   ", g, "items %d ratio %.5f" % (v["items"], v["ratio"]))
for n in (65536, 204800):
    a, b = load(os.path.join(q, "T16_%d_t1024.json" % n)), load(os.path.join(bd, "T_%d_t1024.json" % n))
    if a is None:
        print("T16", n, "MISSING"); continue
    ta, tb = a["plain"]["tokens"], (b["plain"]["tokens"] if b else [])
    first = next((i for i, (x, y) in enumerate(zip(ta, tb)) if x != y), None)
    fe = (a["memory"]["total"] - {x["mark"]: x["used"] for x in a["memory"]["used"]}["end"]) / 2**20
    print("T16", n, "prefill_s %.2f" % (a["plain"]["prefill_ms"] / 1e3), "tf32_prefill_s %s" % ("%.2f" % (b["plain"]["prefill_ms"] / 1e3) if b else "-"),
          "decode_ms %.3f" % (a["plain"]["decode_ms"] / a["plain"]["steps"]), "free_end_MiB %.1f" % fe,
          "tokens_equal_tf32" if b and ta == tb else "first_difference_at %s of %d" % (first, len(ta)))
PY
log "cmp: $(grep -c . "$Q/cmp.txt") lines"
log "D0_DONE"
