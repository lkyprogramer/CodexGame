#!/usr/bin/env bash
# Q4-18 prefix reuse smoke 2 (exploration only, no verdict; adds the P0 replay check and the first-token KL). F = fork $2 (PrefixCache, qwen4-turns). H-S + R4 + read-ahead 12 / V 0 +
# floor 0.35, DFlash2 (q8), tmax 1024, --n 128:
#   D   doc turns 16,384 / 32,768 / 65,536 / 131,072 / 204,800 of doc_204800 (rewind path), reused pass then cold pass
#   C   --chain turns 32,768 / 36,864 / 40,960 / 45,056 of doc_65536 (continue path), --n 256
#   N   the same chain without a draft (plain steps)
# usage (from $LAB): (setsid bash scratch/q4_r2_smoke.sh <package commit> <F commit, full> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/r2_smoke"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; F0="$LAB/runs/q4/bin/astral-q4-94122c59"
QG="$LAB/runs/queue_20261207g"; R="$LAB/runs/q4/q417f_smoke"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
log "package $PC; F $FC; starting"
git -C src/astral fetch -q "$LAB/scratch/q4r_r2.bundle" +q4-m0:refs/heads/q4-m0; sleep 2
bash scratch/q4_precheck.sh "$LAB/scratch/q4r_ahead.bundle" "$FC" "$Q/precheck" > "$Q/precheck.out" 2>&1
log "precheck rc=$?: $(grep -E '^(fmt|clippy|diag)' "$Q/precheck/precheck.txt" 2>/dev/null | tr '\n' ' ')"
bash scratch/safe_io.sh || { log "timing phase: not building"; exit 1; }
B() { CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" \
      CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" nice -n 19 "$@"; }
( cd src/q4m0 && [ "$(git rev-parse HEAD)" = "$FC" ] && B cargo build --release -j 2 -p astral-cli > "$Q/build.log" 2>&1 \
    && cp -p "$LAB/build/q4m0-target/release/astral" "$F" ) || { log "build failed (build.log)"; exit 1; }
log "built $(sha256sum "$F" | cut -c1-16)"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" > /dev/null; log "page cache: read in $(( $(date +%s) - t0 )) s"
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX ASTRAL_Q4_PROFILE ASTRAL_Q4_DENSE_KEEP ASTRAL_Q4_ARENA ASTRAL_Q4_DRAFT ASTRAL_SPEC_LOG ASTRAL_SAMPLE ASTRAL_Q4_IDX_ROWS ASTRAL_Q4_SPARSE_G ASTRAL_GDN_TWOPASS ASTRAL_Q4_DENSE_MMA ASTRAL_Q4_PLE_READERS ASTRAL_Q4_EXPERTS_GGUF ASTRAL_Q4_IQ_MMA ASTRAL_Q4_AHEAD ASTRAL_Q4_AHEAD_MB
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
X="ASTRAL_Q8_WARP_ROWS=4 ASTRAL_Q4_AHEAD=12 ASTRAL_Q4_AHEAD_V=0 ASTRAL_Q4_DRAFT=q8"
g before
X="$X ASTRAL_Q4_DRAFT_FLOOR=0.35"
run "D doc" D "$F" "$X" qwen4-turns "$M" "$D" "$Q/D" --turns 16384,32768,65536,131072,204800 --n 128 --tmax 1024 --capacity 206848 @"$QG/doc_204800.ids"
run "C chain" C "$F" "$X" qwen4-turns "$M" "$D" "$Q/C" --turns 32768,36864,40960,45056 --chain --n 256 --tmax 1024 @"$R/doc_65536.ids"
run "N chain" N "$F" "$X" qwen4-turns "$M" none "$Q/N" --turns 32768,36864,40960,45056 --chain --n 256 --tmax 1024 @"$R/doc_65536.ids"
g after
python3 -IB - "$Q" > "$Q/cmp.txt" 2>&1 <<'PY'
import json, os, sys
q = sys.argv[1]
for t in ("D", "C", "N"):
    try: j = json.load(open(os.path.join(q, t + ".json")))
    except (OSError, ValueError) as e: print(t, "MISSING", e); continue
    for r in j["turns"]:
        print(t, "prompt %7d %-8s skipped %7d replay %s KL %.2e prefill reuse %8.0f cold %8.0f ms | agree %d/%d first %s" % (
            r["prompt"], r["path"], r["skipped"], r["replay_bitwise"], r["first_kl"], r["reuse"]["prefill_ms"], r["cold"]["prefill_ms"],
            r["common_prefix"], len(r["cold"]["tokens"]), r["first_equal"]))
PY
log "cmp: $(tr '\n' ';' < "$Q/cmp.txt" | cut -c1-600)"
log "SMOKE_DONE"
