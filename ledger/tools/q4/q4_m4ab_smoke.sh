#!/usr/bin/env bash
# M4-A1 + A2 + B smoke (exploration only, no verdict; v3.0.245; replaces the A1-only and A1 + A2 smokes, withdrawn
# before they ran). F = fork $2 (629dbfb: 196abb0 A1, 99a50bf A2, 629dbfb B, on 74605e1). All three keep every bit:
#   A1  Session::upload builds and copies only the launch's rows of embedding and PLE input instead of tmax rows (the
#       MTP input path likewise). The tmax scan (v3.0.244) found plain decode growing about 1 us per tmax row.
#   A2  the sparse attention reader runs in 128-row launches, so its split workspace (about 545 KB per row) holds 128
#       rows instead of tmax; the two-pass GDN scratch (about 41 KB per row) only with ASTRAL_GDN_TWOPASS.
#   B   the indexer scores run over 16-row tiles (astral_q4_idx_score_rt, keys in registers, queries in shared memory);
#       ASTRAL_Q4_IDX_ROWS=0 keeps the old kernel, so one T run with it measures B alone.
# Decode speed changes are A1's, memory changes A2's, prefill changes B's (and tmax's).
# Waits (up to 3 h) for queue 2026-12-07g (M2b) to finish; then non-timed: q4_precheck.sh, the release build of F from
# scratch/q4r_ab.bundle, the qwen4 model unit tests; then one GPU job at a time, guard before and after each, nvidia-smi
# memory every 100 ms, CUDA_MODULE_LOADING=EAGER, other ASTRAL_ switches unset. Arms as M2b (k = P1 + dense Q8_0 + FP8
# K / V): ka = k + ASTRAL_Q4_ARENA=1 (draft none), kad = ka + ASTRAL_Q4_DRAFT=q8 with DFlash2.
#   K  selftest (one new case: prefix copy)
#   S  a1 a2 a3 l, qwen4-spec --n 192, kad, tmax 128: compared with M2b's S_<p>_kad token for token, round for round
#   L  doc_204800, kad, --n 256, tmax 128: compared with M2b's L_204800_kad likewise
#   T  plain, ka, --n 64: T17's 8,192 and 65,536 prefixes at tmax 128 and 1024; 204,800 at tmax 512 and 1024
#   T0 as T, 65,536 at tmax 1024 with ASTRAL_Q4_IDX_ROWS=0 (B off): B's share, tokens equal to B on
#   D  kad with DFlash2, doc_204800, --n 64, tmax 256 and 512: does it fit, how much is left
#   N  nsys (cuda trace, no sampling), ka, 65,536 at tmax 1024, --n 2: the new composition (kern_65536_t1024 csv)
#   C  cmp.txt: the comparisons; plain decode ms/token and free memory per length and tmax, beside the scan's (old binary)
# usage (from $LAB): (setsid bash scratch/q4_m4ab_smoke.sh <package commit> <F commit, full> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/m4ab_smoke"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; QG="$LAB/runs/queue_20261207g"; R="$LAB/runs/q4/q417f_smoke"; SC="$LAB/runs/q4/m4_tmax_scan"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
cd "$LAB" || exit 1
log "package $PC; F $FC; waiting for queue 2026-12-07g"
for _ in $(seq 1 360); do grep -q "QUEUE_DONE\|guard rc=3" "$QG/STATUS" 2>/dev/null && break; sleep 30; done
grep -q "QUEUE_DONE" "$QG/STATUS" 2>/dev/null || { log "queue 2026-12-07g did not finish"; exit 1; }
bash scratch/q4_precheck.sh "$LAB/scratch/q4r_ab.bundle" "$FC" "$Q/precheck" > "$Q/precheck.out" 2>&1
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
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX ASTRAL_Q4_PROFILE ASTRAL_Q4_DENSE_KEEP ASTRAL_Q4_ARENA ASTRAL_Q4_DRAFT ASTRAL_SPEC_LOG ASTRAL_SAMPLE
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
K="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_ARENA=1"
run() {  # tag, file stem, arm (ka | ka0 | kad | -), nsys (0 | 1), astral words...
  local tag=$1 stem=$2 arm=$3 ns=$4 used S c e; shift 4
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return; }
  case $arm in ka) e="$K" ;; ka0) e="$K ASTRAL_Q4_IDX_ROWS=0" ;; kad) e="$K ASTRAL_Q4_DRAFT=q8" ;; *) e="" ;; esac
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
  for t in 128 1024; do
    run "T $n tmax $t" "T_${n}_t$t" ka 0 qwen4-spec "$M" none "$Q/T_${n}_t$t" --n 64 --capacity $((n + 2048)) --tmax $t @"$R/doc_$n.ids"
  done
done
for t in 512 1024; do
  run "T 204800 tmax $t" "T_204800_t$t" ka 0 qwen4-spec "$M" none "$Q/T_204800_t$t" --n 64 --capacity 206848 --tmax $t @"$QG/doc_204800.ids"
done
for t in 256 512; do
  run "D 204800 tmax $t" "D_204800_t$t" kad 0 qwen4-spec "$M" "$D" "$Q/D_204800_t$t" --n 64 --capacity 206848 --tmax $t @"$QG/doc_204800.ids"
done
run "T0 65536 tmax 1024 (B off)" T_65536_t1024_b0 ka0 0 qwen4-spec "$M" none "$Q/T_65536_t1024_b0" --n 64 --capacity 67584 --tmax 1024 @"$R/doc_65536.ids"
run "N 65536 tmax 1024" N_65536_t1024 ka 1 qwen4-spec "$M" none "$Q/N_65536_t1024" --n 2 --capacity 67584 --tmax 1024 @"$R/doc_65536.ids"
g after
nice -n 19 nsys stats --report cuda_gpu_kern_sum --format csv --output "$Q/kern_65536_t1024" "$Q/N_65536_t1024.nsys-rep" > "$Q/stats.log" 2>&1
log "nsys stats rc=$?"
python3 -I - "$Q" "$QG" "$SC" > "$Q/cmp.txt" 2>&1 <<'PY'
import json, os, sys
q, qg, sc = sys.argv[1:4]
def load(p):
    try:
        return json.load(open(p))
    except (OSError, ValueError):
        return None
num = lambda rs: [{k: v for k, v in r.items() if not k.endswith("_ms")} for r in rs]
for stem in ["S_%s_kad" % p for p in ("a1", "a2", "a3", "l")] + ["L_204800_kad"]:
    a, b = load(os.path.join(q, stem + ".json")), load(os.path.join(qg, stem + ".json"))
    if a is None or b is None:
        print(stem, "MISSING", a is None, b is None); continue
    same = a["plain"]["tokens"] == b["plain"]["tokens"] and a["spec"]["tokens"] == b["spec"]["tokens"] and num(a["spec"]["rounds"]) == num(b["spec"]["rounds"])
    m = a["memory"]; u = {x["mark"]: x["used"] for x in m["used"]}
    sp = lambda j: j["spec"]["decode_ms"] / (len(j["spec"]["tokens"]) - 1)
    print(stem, "same" if same else "DIFFERENT", "rounds", len(a["spec"]["rounds"]), "free_end_MiB %.1f" % ((m["total"] - u["end"]) / 2**20),
          "plain_ms %.3f / %.3f" % (a["plain"]["decode_ms"] / a["plain"]["steps"], b["plain"]["decode_ms"] / b["plain"]["steps"]),
          "spec_ms %.3f / %.3f (A1 / M2b)" % (sp(a), sp(b)))
for n, ts in ((8192, (128, 1024)), (65536, (128, 1024)), (204800, (512, 1024))):
    base = load(os.path.join(q, "T_%d_t128.json" % n)) if n != 204800 else load(os.path.join(qg, "L_204800_kad.json"))
    for t in ts:
        a, old = load(os.path.join(q, "T_%d_t%d.json" % (n, t))), load(os.path.join(sc, "T_%d_t%d.json" % (n, t)))
        if a is None:
            print("T", n, t, "MISSING"); continue
        m = a["memory"]; u = {x["mark"]: x["used"] for x in m["used"]}
        k = len(a["plain"]["tokens"])
        eq = base is not None and a["plain"]["tokens"][:k] == base["plain"]["tokens"][:k]
        ko = len(old["plain"]["tokens"]) if old else 0
        eqo = old is not None and a["plain"]["tokens"][:ko] == old["plain"]["tokens"]
        print("T", n, "tmax", t, "prefill_s %.2f" % (a["plain"]["prefill_ms"] / 1e3), "decode_ms %.3f" % (a["plain"]["decode_ms"] / a["plain"]["steps"]),
              "scan_decode_ms %s" % ("%.3f" % (old["plain"]["decode_ms"] / old["plain"]["steps"]) if old else "-"),
              "free_end_MiB %.1f" % ((m["total"] - u["end"]) / 2**20),
              "scan_free_end_MiB %s" % ("%.1f" % ((old["memory"]["total"] - {x["mark"]: x["used"] for x in old["memory"]["used"]}["end"]) / 2**20) if old else "-"),
              "tokens_equal_base" if eq else "tokens_DIFFER_base",
              "tokens_equal_scan" if eqo else "tokens_DIFFER_scan")
a, b = load(os.path.join(q, "T_65536_t1024_b0.json")), load(os.path.join(q, "T_65536_t1024.json"))
if a is None or b is None:
    print("T0 65536 tmax 1024 MISSING", a is None, b is None)
else:
    print("T0 65536 tmax 1024 B off: prefill_s %.2f vs B on %.2f;" % (a["plain"]["prefill_ms"] / 1e3, b["plain"]["prefill_ms"] / 1e3),
          "tokens_equal_B_on" if a["plain"]["tokens"] == b["plain"]["tokens"] else "tokens_DIFFER_B_on")
for t in (256, 512):
    a, old = load(os.path.join(q, "D_204800_t%d.json" % t)), load(os.path.join(sc, "D_204800_t%d.json" % t))
    if a is None:
        print("D 204800 tmax", t, "MISSING (did not fit?)"); continue
    fe = lambda j: (j["memory"]["total"] - {x["mark"]: x["used"] for x in j["memory"]["used"]}["end"]) / 2**20
    k = len(a["spec"]["tokens"])
    eq = old is not None and a["spec"]["tokens"] == old["spec"]["tokens"][:k] and num(a["spec"]["rounds"]) == num(old["spec"]["rounds"])
    print("D 204800 tmax", t, "free_end_MiB %.1f" % fe(a), "scan_free_end_MiB %s" % ("%.1f" % fe(old) if old else "-"),
          "prefill_s %.2f" % (a["plain"]["prefill_ms"] / 1e3), "spec_ms %.3f" % (a["spec"]["decode_ms"] / (k - 1)), "rounds", len(a["spec"]["rounds"]),
          "equal_to_plain", a["spec"]["equal_to_plain"], "same_as_scan" if eq else "DIFFERENT_from_scan")
PY
log "cmp: $(grep -c . "$Q/cmp.txt") lines, $(grep -c DIFFER "$Q/cmp.txt") differ"
log "SMOKE_DONE"
