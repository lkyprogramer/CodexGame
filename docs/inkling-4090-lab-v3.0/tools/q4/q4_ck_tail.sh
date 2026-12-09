#!/usr/bin/env bash
# Q4-18 diagnostic (exploration only, no verdict): a checkpoint taken at a position not a multiple of 4, then more generated
# tokens than the indexer raw ring holds (ring = min(tmax + 3, capacity)), then a rewind. The checkpoint keeps no raw indexer
# rows, so the open block's rows before the boundary may have been overwritten; replay_bitwise per turn shows whether the
# rewound state differs from the same launches replayed from a reset. Arms: mod4 = 1 / 3 at tmax 128 (ring 131, wraps),
# mod4 = 0 at tmax 128 (no open rows: control), mod4 = 1 at tmax 2048 (ring 2051, no wrap: control).
# usage (from $LAB): (setsid bash scratch/q4_ck_tail.sh <F commit, full> [out dir name] [bundle] > /dev/null 2>&1 < /dev/null &)
# With a bundle the binary is built first (precheck, then cargo build).
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/${2:-ck_tail}"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
FC=${1:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
cd "$LAB" || exit 1
if [ -n "${3:-}" ]; then
  git -C src/astral fetch -q "$3" +q4-m0:refs/heads/q4-m0; sleep 2
  bash scratch/q4_precheck.sh "$3" "$FC" "$Q/precheck" > "$Q/precheck.out" 2>&1
  log "precheck rc=$?: $(grep -E '^(fmt|clippy|diag)' "$Q/precheck/precheck.txt" 2>/dev/null | tr '\n' ' ')"
  bash scratch/safe_io.sh || { log "timing phase: not building"; exit 1; }
  B() { CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" \
        CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" nice -n 19 "$@"; }
  ( cd src/q4m0 && [ "$(git rev-parse HEAD)" = "$FC" ] && B cargo build --release -j 2 -p astral-cli > "$Q/build.log" 2>&1 \
      && cp -p "$LAB/build/q4m0-target/release/astral" "$F" ) || { log "build failed (build.log)"; exit 1; }
fi
[ -x "$F" ] || { log "no binary $F"; exit 1; }
QG="$LAB/runs/queue_20261207g"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
log "F $FC $(sha256sum "$F" | cut -c1-16); starting"
export CUDA_MODULE_LOADING=EAGER
for v in $(compgen -v ASTRAL_); do unset "$v"; done
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
E="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_EXPERTS_GGUF=$IQ ASTRAL_Q4_DENSE_MMA=f16 ASTRAL_Q8_WARP_ROWS=4 ASTRAL_Q4_AHEAD=16 ASTRAL_Q4_AHEAD_V=0 ASTRAL_Q4_FAST_SMALL=1 ASTRAL_Q4_AHEAD_UP=1 ASTRAL_Q4_GRAPH=2 ASTRAL_Q4_ATTN_MMA=1 ASTRAL_Q4_HC_MMA=1 ASTRAL_Q4_P1_ROUTER=1 ASTRAL_Q4_IDX_MMA=1 ASTRAL_GDN_R8=1 ASTRAL_Q4_GEMM_L=1 ASTRAL_Q4_MOE_NOREP=1 ASTRAL_Q4_HC_FUSE=1"
run() {  # stem, tmax, turns
  local stem=$1 tm=$2 tu=$3 used c
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$stem rc=98: GPU busy ($used MiB used)"; return; }
  env $E timeout 1800 nice -n 10 "$F" qwen4-turns "$M" none "$Q/$stem" --turns "$tu" --capacity 8192 --tmax "$tm" --n 200 @"$QG/doc_32768.ids" > "$Q/$stem.log" 2>&1; c=$?
  log "$stem rc=$c: $(grep -c 'replay bitwise' "$Q/$stem.log") turns logged"
  g "$stem"
}
g before
run m1_t128 128 4097,4105,8001
run m0_t128 128 4096,4104,8000
run m3_t128 128 4099,4107,8003
run m1_t2048 2048 4097,4105,8001
g after
python3 -IB - "$Q" > "$Q/cmp.txt" 2>&1 <<'PY'
import json, os, sys
q = sys.argv[1]
for s in ("m1_t128", "m0_t128", "m3_t128", "m1_t2048"):
    try: j = json.load(open(os.path.join(q, s + ".json")))
    except (OSError, ValueError) as e: print(s, "MISSING", e); continue
    rows = j if isinstance(j, list) else j.get("turns", j.get("rows", []))
    for r in rows:
        print("%-9s prompt %5d %-8s skipped %5d replay_bitwise %-5s first_kl %.2e common %d/%s" % (s, r["prompt"], r["path"], r["skipped"], r["replay_bitwise"], r["first_kl"], r["common_prefix"], r["equal"]))
PY
log "SMOKE_DONE"
