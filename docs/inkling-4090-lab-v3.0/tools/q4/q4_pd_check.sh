#!/usr/bin/env bash
# Q4-21 P-D check (v3.0.361): fmt / clippy, the CLI build, cargo test -p astral-api, then `astral selftest` (GPU, about a minute;
# guard before and after). Not timed.
# usage (from $LAB): (setsid bash scratch/q4_pd_check.sh <fork commit, full> <bundle, absolute> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/pd_check"; rm -rf "$Q"; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
FC=${1:?fork commit}; BU=${2:?bundle}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; CORPUS="$LAB/runs/t17/inputs/corpus.txt"
cd "$LAB" || exit 1
bash scratch/q4_precheck.sh "$BU" "$FC" "$Q/precheck" > "$Q/precheck.out" 2>&1
log "precheck rc=$?: $(grep -E '^(fmt|clippy|diag)' "$Q/precheck/precheck.txt" 2>/dev/null | tr '\n' ' ')"
B() { CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" \
      CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" nice -n 19 "$@"; }
( cd src/q4m0 && [ "$(git rev-parse HEAD)" = "$FC" ] && B cargo build --release -j 2 -p astral-cli > "$Q/build.log" 2>&1 \
    && cp -p "$LAB/build/q4m0-target/release/astral" "$F" ) || { log "build failed: $(grep -E '^error' -A6 "$Q/build.log" | head -20 | tr '\n' ' ')"; log PD_DONE; exit 1; }
( cd src/q4m0 && ASTRAL_Q4_TOK_TEST_JSON="$M/tokenizer-compat/tokenizer.json" ASTRAL_Q4_TOK_TEST_TEXT="$CORPUS" \
    B cargo test --release -j 2 -p astral-api > "$Q/test_api.log" 2>&1 ); log "cargo test -p astral-api rc=$?: $(grep -E '^test result' "$Q/test_api.log" | head -1)"
grep -E "^test .*FAILED|panicked" "$Q/test_api.log" | head -5 >> "$Q/STATUS"
guard > "$Q/guard_before.txt" 2>&1 || { log "guard rc=3 before"; exit 3; }
used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
if [ "$used" -lt 1024 ]; then
  timeout 900 nice -n 10 "$F" selftest > "$Q/selftest.log" 2>&1; log "selftest rc=$?: $(grep -ciE 'fail' "$Q/selftest.log") lines with fail"
  grep -E "sample_cand" "$Q/selftest.log" | cut -c1-400 >> "$Q/STATUS"
else log "GPU busy ($used MiB): selftest skipped"; fi
guard > "$Q/guard_after.txt" 2>&1 || { log "guard rc=3 after"; exit 3; }
log PD_DONE
