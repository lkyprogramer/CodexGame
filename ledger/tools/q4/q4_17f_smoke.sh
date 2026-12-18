#!/usr/bin/env bash
# Q4-17f smoke for M2b (exploration only, no verdict; v3.0.241). F = fork $2: the DFlash2 draft launches the trunk's
# kernel modules (no second KernelRegistry) and, with ASTRAL_Q4_ARENA=1, is carved from its own VMM range. Arms, all
# ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 (M2a's k):
#   kad  k + ASTRAL_Q4_ARENA=1 + ASTRAL_Q4_DRAFT=q8      kd  k + ASTRAL_Q4_DRAFT=q8 (no arena: the shared modules alone)
#   ka   k + ASTRAL_Q4_ARENA=1 (profiles, no draft)
# Waits (up to 3 h) until xb01_hi2.sh is not running; then non-timed: q4_precheck.sh, the release build of F from
# scratch/q4r_17f.bundle, the qwen4 model unit tests; then one GPU job at a time, guard before and after each, nvidia-smi
# memory every 100 ms, CUDA_MODULE_LOADING=EAGER, other ASTRAL_ switches unset:
#   K  selftest
#   S  a1 a2 a3 l (queue 2026-12-07a's ids), qwen4-spec --n 192: kad; and kd on a1
#   L  T17's ids with DFlash2, --n 256: kad at 204,800 (capacity 206,848) and 131,072 (capacity 133,120)
#   R  nsys profile --trace=cuda (no sampling), plain only, draft none, ka, --n 2, on the first 8,192 and 65,536 of
#      T17's ids (capacity + 2,048); nsys stats cuda_gpu_kern_sum (the prefill hot-spot table for M4)
#   C  kad must equal q417de_smoke's kad token for token and round for round (S and L): same kernels, same bits
# usage (from $LAB): (setsid bash scratch/q4_17f_smoke.sh <package commit> <F commit, full> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/q417f_smoke"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; Q7A="$LAB/runs/queue_20261207a"; LD="$LAB/runs/q4/longdoc_t17"; OLD="$LAB/runs/q4/q417de_smoke"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
cd "$LAB" || exit 1
log "package $PC; F $FC; waiting for xb01_hi2.sh"
for _ in $(seq 1 360); do pgrep -f "scratch/xb01_hi2\.sh" > /dev/null || break; sleep 30; done
pgrep -f "scratch/xb01_hi2\.sh" > /dev/null && { log "HI2 still running"; exit 1; }
bash scratch/q4_precheck.sh "$LAB/scratch/q4r_17f.bundle" "$FC" "$Q/precheck" > "$Q/precheck.out" 2>&1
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
for p in a1 a2 a3 l; do cp "$Q7A/$p.ids" "$Q/$p.ids" || { log "ids copy failed"; exit 1; }; done
for n in 131072 204800; do
  [ "$(wc -w < "$LD/doc_$n.ids")" -eq "$n" ] || { log "doc_$n.ids has the wrong length"; exit 1; }
done
for n in 8192 65536; do
  python3 -I -c 'import sys; w = open(sys.argv[1]).read().split(); n = int(sys.argv[2]); open(sys.argv[3], "w").write(" ".join(w[:n]) + "\n")' \
    "$LD/doc_131072.ids" "$n" "$Q/doc_$n.ids"
  [ "$(wc -w < "$Q/doc_$n.ids")" -eq "$n" ] || { log "doc_$n.ids has the wrong length"; exit 1; }
done
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX ASTRAL_Q4_PROFILE ASTRAL_Q4_DENSE_KEEP ASTRAL_Q4_ARENA ASTRAL_Q4_DRAFT
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
K="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8"
run() {  # tag, file stem, arm (ka | kd | kad | -), nsys (0 | 1), astral words...
  local tag=$1 stem=$2 arm=$3 ns=$4 used S c e; shift 4
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return; }
  case $arm in ka) e="$K ASTRAL_Q4_ARENA=1" ;; kd) e="$K ASTRAL_Q4_DRAFT=q8" ;; kad) e="$K ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8" ;; *) e="" ;; esac
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  if [ "$ns" = 1 ]; then
    env $e timeout 3600 nsys profile --trace=cuda --sample=none --cpuctxsw=none --force-overwrite true -o "$Q/$stem" "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
  else
    env $e timeout 3600 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
  fi
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(grep -E '^qwen4-spec' "$Q/$stem.log" | tail -1 | cut -c1-200)"
  g "$stem"
}
g before
run "K selftest" K_selftest - 0 selftest
for p in a1 a2 a3 l; do run "S $p kad" "S_${p}_kad" kad 0 qwen4-spec "$M" "$D" "$Q/S_${p}_kad" --n 192 @"$Q/$p.ids"; done
run "S a1 kd" S_a1_kd kd 0 qwen4-spec "$M" "$D" "$Q/S_a1_kd" --n 192 @"$Q/a1.ids"
run "L 204800 kad" L_204800_kad kad 0 qwen4-spec "$M" "$D" "$Q/L_204800_kad" --n 256 --capacity 206848 @"$LD/doc_204800.ids"
run "L 131072 kad" L_131072_kad kad 0 qwen4-spec "$M" "$D" "$Q/L_131072_kad" --n 256 --capacity 133120 @"$LD/doc_131072.ids"
run "R 8192 ka" R_8192_ka ka 1 qwen4-spec "$M" none "$Q/R_8192_ka" --n 2 --capacity 10240 @"$Q/doc_8192.ids"
run "R 65536 ka" R_65536_ka ka 1 qwen4-spec "$M" none "$Q/R_65536_ka" --n 2 --capacity 67584 @"$Q/doc_65536.ids"
g after
for n in 8192 65536; do
  nice -n 19 nsys stats --report cuda_gpu_kern_sum --format csv --output "$Q/kern_$n" "$Q/R_${n}_ka.nsys-rep" > "$Q/stats_$n.log" 2>&1
  log "nsys stats $n rc=$?"
done
python3 -I - "$Q" "$OLD" > "$Q/cmp.txt" 2>&1 <<'PY'
import json, os, sys
q, old = sys.argv[1:3]
bad = []
for stem in ["S_%s_kad" % p for p in ("a1", "a2", "a3", "l")] + ["L_204800_kad", "L_131072_kad"]:
    try:
        a, b = (json.load(open(os.path.join(d, stem + ".json"))) for d in (q, old))
    except (OSError, ValueError) as e:
        bad.append("%s: %s" % (stem, e)); continue
    same = a["plain"]["tokens"] == b["plain"]["tokens"] and a["spec"]["tokens"] == b["spec"]["tokens"] and a["spec"]["rounds"] == b["spec"]["rounds"]
    m = a["memory"]; u = {x["mark"]: x["used"] for x in m["used"]}
    print(stem, "same" if same else "DIFFERENT", "free_end_MiB %.1f" % ((m["total"] - u["end"]) / 2**20),
          "draft_stage_MiB %.1f" % ((u["draft"] - u["session"]) / 2**20), "draft_arena", a.get("draft_arena"), "ledger", m["ledger_match"])
    if not same:
        bad.append(stem + " differs")
print("RESULT", "SAME" if not bad else "CHECK " + "; ".join(bad))
PY
log "C: $(tail -1 "$Q/cmp.txt")"
log "SMOKE_DONE"
