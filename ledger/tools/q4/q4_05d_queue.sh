#!/usr/bin/env bash
# Queue 2026-12-05d (v3.0.192): Q4-10a repair round 1 and the M1 regression on the repaired build.
#   1. builds fork commit $2 (q4-m0 129614c7: the Qwen4 session's GEMVs are launch-invariant) from
#      scratch/q4r.bundle in src/q4m0 under nice; fmt check; qwen4 unit tests;
#   2. astral selftest (GPU): every case, and the launch-invariant GEMV case by name;
#   3. Q4-10a, frozen q4_10a_run.sh and gates, all five arms; then whether the t128 layer files carry the same sha256
#      as in the run that failed (cmp.json there): the repair must not change launches of 128;
#   4. Q4-08 on the new binary (prompts, oracle and comparator of queue x): one-token steps and the short prompts
#      ran the block-per-row kernel before, so their arithmetic changed;
#   5. Q4-09 on the new binary (partial launches changed too). Q4-09b runs only if step 3 found t128 files that
#      differ; otherwise its GPU inputs and outputs are the same bits as before and its PASS carries over.
# Tools come from the lab package at commit $1 ($LAB/pkg_<commit>; these tools are unchanged since b44e374). Needs an
# idle GPU; the CPU diagnosis (scratch/q410a_diag, no GPU) may still run. QUEUE_DONE only says the queue ended; the
# outcome is the RESULT line.
# usage (from $LAB): setsid bash scratch/queue_20261205d.sh <package commit> <fork commit, full hash>
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261205d"; [ -e "$Q" ] && { echo "queue dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?fork commit}
P="$LAB/pkg_$PC"; OLD="$LAB/runs/q4/bin/astral-q4-f39b7c24"
for f in q4_10a_run.sh q4_09_run.sh q4_09b_run.sh q4gpu_cmp.py; do [ -f "$P/tools/q4/$f" ] || { log "missing $f in $P"; log "RESULT not run"; exit 1; }; done
[ -f "$LAB/scratch/q4r.bundle" ] || { log "bundle missing"; log "RESULT not run"; exit 1; }
OLD10A=$(cat "$LAB/runs/q4/LATEST_Q410A" 2>/dev/null)
log "package $PC, fork $FC; Q4-10a run that failed: $OLD10A"
while pgrep -f '^bash scratch/queue_2026120(4[a-z]|5[a-c])[.]sh' > /dev/null; do sleep 60; done  # any other queue
cd "$LAB" || exit 1
git -C src/astral fetch -q "$LAB/scratch/q4r.bundle" +q4-m0:refs/heads/q4-m0 \
  && git -C src/q4m0 reset -q --hard && git -C src/q4m0 clean -fdq crates && git -C src/q4m0 checkout -q --detach "$FC" \
  && [ "$(git -C src/q4m0 rev-parse HEAD)" = "$FC" ] || { log "checkout of $FC failed"; log "RESULT not run"; exit 1; }
export CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
(cd src/q4m0 && nice -n 19 cargo build --release -j 2 -p astral-cli) > "$Q/build.log" 2>&1 || { log "build failed: $(grep -m1 -E '^error' "$Q/build.log")"; log "RESULT not run"; exit 1; }
(cd src/q4m0 && cargo fmt -p astral-cli -- --check) > "$Q/fmt.log" 2>&1; log "fmt rc=$?"
(cd src/q4m0 && nice -n 19 cargo test --release -j 2 -p astral-model --lib qwen4::) > "$Q/test.log" 2>&1 || { log "qwen4 unit tests failed"; log "RESULT not run"; exit 1; }
log "tests: $(grep -m1 'test result' "$Q/test.log")"
B="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
cp -p "$CARGO_TARGET_DIR/release/astral" "$B" || exit 1
log "built $FC: $(sha256sum "$B" | cut -c1-64)"
gpu_idle() { local used; used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] || { log "GPU busy before $1: $used MiB used"; log "RESULT not run"; exit 1; }; }
guard > "$Q/guard0.txt" 2>&1 || { log "guard rc=3"; exit 3; }
gpu_idle selftest
"$B" selftest > "$Q/selftest.out" 2>&1; src=$?
log "selftest rc=$src $(tail -1 "$Q/selftest.out"); $(grep -A1 'launch-invariant' "$Q/selftest.out" | tr -s ' ' | tr '\n' ' ')"
guard > "$Q/guard_selftest.txt" 2>&1 || { log "guard rc=3 after selftest"; exit 3; }
gpu_idle Q4-10a
bash "$P/tools/q4/q4_10a_run.sh" "$B" > "$Q/q410a.log" 2>&1; c=$?
R=$(cat "$LAB/runs/q4/LATEST_Q410A" 2>/dev/null); log "Q4-10a rc=$c $(tail -1 "$R/STATUS" 2>/dev/null)"
[ $c = 3 ] && { log "guard rc=3: stopped"; exit 3; }
V10=$(tail -1 "$R/cmp.out" 2>/dev/null || echo none)
T128=$("$LAB/venv-convert/bin/python" -I -c 'import json, sys
a, b = (json.load(open(p + "/cmp.json"))["sha256"] for p in sys.argv[1:3])
k = [x for x in b if x.startswith("t128.")]
print("same" if k and all(a.get(x) == b[x] for x in k) else "differ " + ",".join(x for x in k if a.get(x) != b[x]))' "$OLD10A" "$R" 2>&1)
log "Q4-10a $V10; t128 files against $OLD10A: $T128"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; TOK="$MODELS/qwen4/qwen-qwen4-35b-a3b@849378c/tokenizer-compat/tokenizer.json"
RD=$(cat "$LAB/runs/q4/LATEST_REFD" 2>/dev/null)
O="$LAB/runs/q4/gpu_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" || exit 1; echo "$O" > "$LAB/runs/q4/LATEST_GPU"
log "Q4-08 run $O oracle $RD"
gpu_idle Q4-08
ran=0
for p in p1 p2 p3; do
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 1000 > "$O/$p.mem" 2>/dev/null &
  S=$!
  timeout 2400 "$B" qwen4-gpu "$M" "$O/$p" --teacher "$RD/$p" --generate 32 @"$RD/$p.ids" > "$O/$p.log" 2>&1; c=$?
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "Q4-08 $p rc=$c peak $(sort -n "$O/$p.mem" | tail -1) MiB: $(tail -1 "$O/$p.log")"
  guard > "$Q/guard_$p.txt" 2>&1 || { log "guard rc=3 after $p"; exit 3; }
  [ $c = 0 ] || break
  ran=$((ran + 1))
done
"$LAB/venv-q4/bin/python" -I "$P/tools/q4/q4gpu_cmp.py" "$RD" "$O" "$TOK" > "$O/cmp.out" 2>&1; crc=$?
V8=$(tail -1 "$O/cmp.out"); log "Q4-08 prompts $ran/3 cmp rc=$crc $V8"
gpu_idle Q4-09
bash "$P/tools/q4/q4_09_run.sh" "$B" "$FC" > "$Q/q409.log" 2>&1; c=$?
R9=$(cat "$LAB/runs/q4/LATEST_Q409"); log "Q4-09 rc=$c $(tail -1 "$R9/STATUS")"
[ $c = 3 ] && { log "guard rc=3: stopped"; exit 3; }
V9=$(tail -1 "$R9/cmp.out" 2>/dev/null || echo none); V9B="carried over (t128 same bits)"
if [ "$T128" != same ]; then
  bash "$P/tools/q4/q4_09b_run.sh" "$B" "$OLD" > "$Q/q409b.log" 2>&1; c=$?
  R9B=$(cat "$LAB/runs/q4/LATEST_Q409B"); log "Q4-09b rc=$c $(tail -1 "$R9B/STATUS")"
  [ $c = 3 ] && { log "guard rc=3: stopped"; exit 3; }
  V9B=$(tail -1 "$R9B/cmp.out" 2>/dev/null || echo none)
fi
guard > "$Q/guard_end.txt" 2>&1; log "guard rc=$?"
log "RESULT selftest rc=$src; Q4-10a $V10 (t128 $T128); Q4-08 $ran/3 $V8; Q4-09 $V9; Q4-09b $V9B"
log QUEUE_DONE
