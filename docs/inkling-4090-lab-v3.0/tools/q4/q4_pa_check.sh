#!/usr/bin/env bash
# Q4-21 P-A check (v3.0.357): audit F1 / F6 fixes on the fork. Not timed; no GPU job: scratch/q4_precheck.sh (fmt, clippy), then
# cargo test -p astral-api (all its tests; the release tokenizer and corpus for par_pieces_keep_real_ids).
# usage (from $LAB): (setsid bash scratch/q4_pa_check.sh <fork commit, full> <bundle, absolute> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/pa_check"; rm -rf "$Q"; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
FC=${1:?fork commit}; BU=${2:?bundle}
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; CORPUS="$LAB/runs/t17/inputs/corpus.txt"
cd "$LAB" || exit 1
bash scratch/q4_precheck.sh "$BU" "$FC" "$Q/precheck" > "$Q/precheck.out" 2>&1
log "precheck rc=$?: $(grep -E '^(fmt|clippy|diag)' "$Q/precheck/precheck.txt" 2>/dev/null | tr '\n' ' ')"
B() { CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" \
      CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" nice -n 19 "$@"; }
( cd src/q4m0 && [ "$(git rev-parse HEAD)" = "$FC" ] && ASTRAL_Q4_TOK_TEST_JSON="$M/tokenizer-compat/tokenizer.json" ASTRAL_Q4_TOK_TEST_TEXT="$CORPUS" \
    B cargo test --release -j 2 -p astral-api > "$Q/test_api.log" 2>&1 ); log "cargo test -p astral-api rc=$?: $(grep -E '^test result' "$Q/test_api.log" | tr '\n' ' ')"
grep -E "^test .*(FAILED|ok)$" "$Q/test_api.log" | grep -E "parse_call|bare_tools|token_ids|dropped_worker|FAILED" >> "$Q/STATUS"
log PA_DONE
