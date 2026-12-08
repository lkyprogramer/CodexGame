#!/usr/bin/env bash
# Q4-17V smoke (exploration only, no verdict). F = fork $2: Q8_0 x2/x4/x8 GEMV with R rows per warp (ASTRAL_Q8_WARP_ROWS, opt-in,
# meant to be bit-identical). H-S + DFlash2 (DRAFT=q8), tmax 1024: a1 / a3 --n 192 (x2 interleaved) and 204,800 --n 256:
# base 94122c5, F default (R 1), R 2 / R 4 for N >= 4096, R 2 for every N. Every token list must equal base's (C0).
# usage (from $LAB): (setsid bash scratch/q4_wr_smoke.sh <package commit> <F commit, full> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/wr_smoke"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; F0="$LAB/runs/q4/bin/astral-q4-94122c59"
QG="$LAB/runs/queue_20261207g"; R="$LAB/runs/q4/q417f_smoke"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
log "package $PC; F $FC; starting"
git -C src/astral fetch -q "$LAB/scratch/q4r_wr.bundle" +q4-m0:refs/heads/q4-m0; sleep 2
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
cfg() { case $1 in base) echo "$F0|";; r1) echo "$F|";; r2) echo "$F|ASTRAL_Q8_WARP_ROWS=2";; r4) echo "$F|ASTRAL_Q8_WARP_ROWS=4";; r2all) echo "$F|ASTRAL_Q8_WARP_ROWS=2 ASTRAL_Q8_WARP_ROWS_MIN_N=0";; esac; }
g before
for r in 1 2; do
  for v in base r1 r2 r4 r2all; do IFS='|' read -r b xe <<< "$(cfg $v)"; xe="$xe ASTRAL_Q4_DRAFT=q8"
    for p in a1 a3; do run "S $p $v $r" "S_${p}_${v}_$r" "$b" "$xe" qwen4-spec "$M" "$D" "$Q/S_${p}_${v}_$r" --n 192 --tmax 1024 @"$QG/$p.ids"; done
  done
done
SV="base r1 r2 r4 r2all"
for v in $SV; do IFS='|' read -r b xe <<< "$(cfg $v)"; xe="$xe ASTRAL_Q4_DRAFT=q8"
  run "S L $v" "SL_$v" "$b" "$xe" qwen4-spec "$M" "$D" "$Q/SL_$v" --n 256 --capacity 206848 --tmax 1024 @"$QG/doc_204800.ids"
done
g after
python3 -IB - "$Q" > "$Q/cmp.txt" 2>&1 <<'PY'
import json, os, sys
q = sys.argv[1]
def ld(s):
    try: return json.load(open(os.path.join(q, s + ".json")))
    except (OSError, ValueError): return None
V = ("base", "r1", "r2", "r4", "r2all")
for s in ["S_a1_%s_1", "S_a1_%s_2", "S_a3_%s_1", "S_a3_%s_2", "SL_%s"]:
    b = ld(s % "base")
    for v in V:
        j = ld(s % v)
        if not j or not b: print(s % v, "MISSING"); continue
        print("%-14s" % (s % v), "prefill_s %.2f spec_ms %.3f rounds %d" % (j["spec"]["prefill_ms"] / 1e3, j["spec"]["decode_ms"] / (len(j["spec"]["tokens"]) - 1), len(j["spec"]["rounds"])),
              "tokens", "EQUAL" if j["spec"]["tokens"] == b["spec"]["tokens"] and j["spec"]["equal_to_plain"] else "DIFFER")
PY
log "cmp: $(tr '\n' ';' < "$Q/cmp.txt" | cut -c1-600)"
log "SMOKE_DONE"
