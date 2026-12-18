#!/usr/bin/env bash
# M4-B2 + D smoke (exploration only, no verdict; v3.0.245). F = fork $2 (a69340d: d837691 B2 and a69340d D on 629dbfb,
# the A1 + A2 + B smoke's fork). Both keep every bit:
#   B2  astral_q4_idx_score_rt makes 32 dot products per warp pass (8 block keys in registers) and finishes them with one
#       reduce-scatter in warp_sum's tree (31 shuffles instead of 160); ASTRAL_Q4_IDX_ROWS=0 keeps the old kernel.
#   D   astral_q4_attn_sparse8_g: one block per (KV head, split, token) for launches of more than 8 tokens, the split's
#       K / V bytes staged in shared memory once for the KV head's 8 query heads (the old kernel read them once per
#       head); ASTRAL_Q4_SPARSE_G=0 keeps the old kernel.
# Waits (up to 6 h) until the A1 + A2 + B smoke (runs/q4/m4ab_smoke) has ended; stops if that one stopped on guard rc=3.
# Then as there: non-timed q4_precheck.sh, the release build of F from scratch/q4r_bd.bundle, the qwen4 model unit
# tests; one GPU job at a time, guard before and after each, nvidia-smi memory every 100 ms, CUDA_MODULE_LOADING=EAGER,
# other ASTRAL_ switches unset; arms ka = P1 + dense Q8_0 + FP8 K / V + arena, kad = ka + DFlash2 Q8_0.
#   K  selftest (new cases: 10 astral_q4_idx_score_rt, 5 astral_q4_attn_sparse8_g)
#   S  a1 a2 a3 l, kad, --n 192, tmax 128: against M2b's S_<p>_kad token for token, round for round
#   L  doc_204800, kad, --n 256, tmax 128: against M2b's L_204800_kad likewise
#   T  plain, ka, --n 64, tmax 1024: 8,192, 65,536 and 204,800, against the A1 + A2 + B smoke's T runs (B1, old reader)
#   T1 65,536 at tmax 1024 with ASTRAL_Q4_SPARSE_G=0 (B2 without D): D's share, tokens equal
#   N  nsys (cuda trace, no sampling), ka, 65,536 at tmax 1024, --n 2 (kern_65536_t1024 csv)
#   C  cmp.txt
# usage (from $LAB): (setsid bash scratch/q4_m4bd_smoke.sh <package commit> <F commit, full> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/m4bd_smoke"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; QG="$LAB/runs/queue_20261207g"; R="$LAB/runs/q4/q417f_smoke"; AB="$LAB/runs/q4/m4ab_smoke"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
cd "$LAB" || exit 1
log "package $PC; F $FC; waiting for the A1 + A2 + B smoke"
for _ in $(seq 1 720); do pgrep -f "scratch/q4_m4ab_smoke.sh" > /dev/null || break; sleep 30; done
pgrep -f "scratch/q4_m4ab_smoke.sh" > /dev/null && { log "the A1 + A2 + B smoke is still running"; exit 1; }
grep -q "guard rc=3" "$AB/STATUS" 2>/dev/null && { log "the A1 + A2 + B smoke stopped on guard rc=3"; exit 3; }
log "A1 + A2 + B smoke: $(tail -1 "$AB/STATUS" | cut -c1-120)"
bash scratch/q4_precheck.sh "$LAB/scratch/q4r_bd.bundle" "$FC" "$Q/precheck" > "$Q/precheck.out" 2>&1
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
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX ASTRAL_Q4_PROFILE ASTRAL_Q4_DENSE_KEEP ASTRAL_Q4_ARENA ASTRAL_Q4_DRAFT ASTRAL_SPEC_LOG ASTRAL_SAMPLE ASTRAL_Q4_IDX_ROWS ASTRAL_Q4_SPARSE_G ASTRAL_GDN_TWOPASS
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
K="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_ARENA=1"
run() {  # tag, file stem, arm (ka | kag0 | kad | -), nsys (0 | 1), astral words...
  local tag=$1 stem=$2 arm=$3 ns=$4 used S c e; shift 4
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return; }
  case $arm in ka) e="$K" ;; kag0) e="$K ASTRAL_Q4_SPARSE_G=0" ;; kad) e="$K ASTRAL_Q4_DRAFT=q8" ;; *) e="" ;; esac
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  if [ "$ns" = 1 ]; then
    env $e timeout 3600 nsys profile --trace=cuda --sample=none --cpuctxsw=none --force-overwrite true -o "$Q/$stem" "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
  else
    env $e timeout 3600 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
  fi
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(grep -E '^qwen4-spec|cases passed|rror' "$Q/$stem.log" | tail -1 | cut -c1-200)"
  g "$stem"
}
g before
run "K selftest" K_selftest - 0 selftest
for p in a1 a2 a3 l; do run "S $p kad" "S_${p}_kad" kad 0 qwen4-spec "$M" "$D" "$Q/S_${p}_kad" --n 192 @"$QG/$p.ids"; done
run "L 204800 kad" L_204800_kad kad 0 qwen4-spec "$M" "$D" "$Q/L_204800_kad" --n 256 --capacity 206848 @"$QG/doc_204800.ids"
for n in 8192 65536; do
  run "T $n tmax 1024" "T_${n}_t1024" ka 0 qwen4-spec "$M" none "$Q/T_${n}_t1024" --n 64 --capacity $((n + 2048)) --tmax 1024 @"$R/doc_$n.ids"
done
run "T 204800 tmax 1024" T_204800_t1024 ka 0 qwen4-spec "$M" none "$Q/T_204800_t1024" --n 64 --capacity 206848 --tmax 1024 @"$QG/doc_204800.ids"
run "T1 65536 tmax 1024 (D off)" T_65536_t1024_d0 kag0 0 qwen4-spec "$M" none "$Q/T_65536_t1024_d0" --n 64 --capacity 67584 --tmax 1024 @"$R/doc_65536.ids"
run "N 65536 tmax 1024" N_65536_t1024 ka 1 qwen4-spec "$M" none "$Q/N_65536_t1024" --n 2 --capacity 67584 --tmax 1024 @"$R/doc_65536.ids"
g after
nice -n 19 nsys stats --report cuda_gpu_kern_sum --format csv --output "$Q/kern_65536_t1024" "$Q/N_65536_t1024.nsys-rep" > "$Q/stats.log" 2>&1
log "nsys stats rc=$?"
python3 -I - "$Q" "$QG" "$AB" > "$Q/cmp.txt" 2>&1 <<'PY'
import json, os, sys
q, qg, ab = sys.argv[1:4]
def load(p):
    try:
        return json.load(open(p))
    except (OSError, ValueError):
        return None
num = lambda rs: [{k: v for k, v in r.items() if not k.endswith("_ms")} for r in rs]
fe = lambda j: (j["memory"]["total"] - {x["mark"]: x["used"] for x in j["memory"]["used"]}["end"]) / 2**20
for stem in ["S_%s_kad" % p for p in ("a1", "a2", "a3", "l")] + ["L_204800_kad"]:
    a, b = load(os.path.join(q, stem + ".json")), load(os.path.join(qg, stem + ".json"))
    if a is None or b is None:
        print(stem, "MISSING", a is None, b is None); continue
    same = a["plain"]["tokens"] == b["plain"]["tokens"] and a["spec"]["tokens"] == b["spec"]["tokens"] and num(a["spec"]["rounds"]) == num(b["spec"]["rounds"])
    sp = lambda j: j["spec"]["decode_ms"] / (len(j["spec"]["tokens"]) - 1)
    print(stem, "same" if same else "DIFFERENT", "rounds", len(a["spec"]["rounds"]), "free_end_MiB %.1f" % fe(a),
          "prefill_s %.2f / %.2f" % (a["plain"]["prefill_ms"] / 1e3, b["plain"]["prefill_ms"] / 1e3),
          "spec_ms %.3f / %.3f (B2 + D / M2b)" % (sp(a), sp(b)))
for stem in ("T_8192_t1024", "T_65536_t1024", "T_204800_t1024", "T_65536_t1024_d0"):
    a, old = load(os.path.join(q, stem + ".json")), load(os.path.join(ab, stem.replace("_d0", "") + ".json"))
    if a is None:
        print(stem, "MISSING"); continue
    eq = old is not None and a["plain"]["tokens"] == old["plain"]["tokens"]
    print(stem, "prefill_s %.2f" % (a["plain"]["prefill_ms"] / 1e3), "ab_prefill_s %s" % ("%.2f" % (old["plain"]["prefill_ms"] / 1e3) if old else "-"),
          "decode_ms %.3f" % (a["plain"]["decode_ms"] / a["plain"]["steps"]), "free_end_MiB %.1f" % fe(a),
          "tokens_equal_ab" if eq else "tokens_DIFFER_ab")
b0 = load(os.path.join(ab, "T_65536_t1024_b0.json"))
if b0 is not None:
    print("ab T_65536_t1024_b0 (old indexer, old reader) prefill_s %.2f" % (b0["plain"]["prefill_ms"] / 1e3))
PY
log "cmp: $(grep -c . "$Q/cmp.txt") lines, $(grep -c -e DIFFER -e MISSING "$Q/cmp.txt") differ or missing"
log "SMOKE_DONE"
