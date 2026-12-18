#!/usr/bin/env bash
# v3.0.414 selftest (correctness only, no timing): fork commit with q4_iq_group_cases (astral_gemv_<iq>_grouped at 32 / 40 / 64 slots, both
# ballots and the multi-pass slot loop, vs launch_ids bit for bit). Precheck, build, the full selftest; every case must pass.
#
# usage (from $LAB): (setsid bash scratch/q4_iqg_selftest.sh <package commit> <F commit, full> <bundle, absolute> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/iqg_selftest"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}; BU=${3:?bundle}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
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
export CUDA_MODULE_LOADING=EAGER
for v in $(compgen -v ASTRAL_); do unset "$v"; done
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
g before
used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB used)"; exit 1; }
timeout 1200 "$F" selftest > "$Q/K.log" 2>&1; log "selftest rc=$?: $(grep -E 'cases passed' "$Q/K.log" | tail -1)"
grep -E '^FAIL' "$Q/K.log" | head -5 | cut -c1-260 >> "$Q/STATUS"
grep -E 'astral_gemv_iq grouped' "$Q/K.log" > "$Q/iqg_cases.txt"
log "iq grouped cases: $(grep -c 'astral_gemv_iq grouped' "$Q/K.log") lines, $(grep -E 'astral_gemv_iq grouped' "$Q/K.log" | grep -c -i 'pass')  pass-tagged"
g after
log "IQG_DONE"
