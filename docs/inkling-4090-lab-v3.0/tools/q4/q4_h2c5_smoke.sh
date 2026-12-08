#!/usr/bin/env bash
# Q4-17Q H2c step 5 smoke (exploration only, no verdict; v3.0.258). F = fork $2: Q8_0 GEMV (decode and verify x2 / x4 / x8) without I2F;
# meant to be bit-identical. Every B / S run for H-S (hs) and for R0 (r0: NVFP4 experts). Also S a1 / a3 and L 204,800 with DFlash2 (verify = grouped kernel). Non-timed precheck + build of scratch/q4r_h2c5.bundle; then
#   K   selftest (all IQ cases)
#   B   back to back, plain H-S (arm ka + IQ3_S): base 9cc7ea3 then F, a1 --n 128 and 65,536 tmax 1024 --n 128 (x2 each order);
#       F's tokens must equal base's (C0)
# usage (from $LAB): (setsid bash scratch/q4_h2c5_smoke.sh <package commit> <F commit, full> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/h2c5_smoke"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; F0="$LAB/runs/q4/bin/astral-q4-9cc7ea35"
QG="$LAB/runs/queue_20261207g"; R="$LAB/runs/q4/q417f_smoke"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
log "package $PC; F $FC; starting"
bash scratch/q4_precheck.sh "$LAB/scratch/q4r_h2c5.bundle" "$FC" "$Q/precheck" > "$Q/precheck.out" 2>&1
log "precheck rc=$?: $(grep -E '^(fmt|clippy|diag)' "$Q/precheck/precheck.txt" 2>/dev/null | tr '\n' ' ')"
bash scratch/safe_io.sh || { log "timing phase: not building"; exit 1; }
B() { CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" \
      CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" nice -n 19 "$@"; }
( cd src/q4m0 && [ "$(git rev-parse HEAD)" = "$FC" ] && B cargo build --release -j 2 -p astral-cli > "$Q/build.log" 2>&1 \
    && cp -p "$LAB/build/q4m0-target/release/astral" "$F" ) || { log "build failed (build.log)"; exit 1; }
log "built $(sha256sum "$F" | cut -c1-16)"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" > /dev/null; log "page cache: read in $(( $(date +%s) - t0 )) s"
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX ASTRAL_Q4_PROFILE ASTRAL_Q4_DENSE_KEEP ASTRAL_Q4_ARENA ASTRAL_Q4_DRAFT ASTRAL_SPEC_LOG ASTRAL_SAMPLE ASTRAL_Q4_IDX_ROWS ASTRAL_Q4_SPARSE_G ASTRAL_GDN_TWOPASS ASTRAL_Q4_DENSE_MMA ASTRAL_Q4_PLE_READERS ASTRAL_Q4_EXPERTS_GGUF ASTRAL_Q4_IQ_MMA
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
E0="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_ARENA=1"
run() {  # tag, stem, binary, astral words...
  local tag=$1 stem=$2 bin=$3 used c; shift 3
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return; }
  env $E $XE timeout 3600 "$bin" "$@" > "$Q/$stem.log" 2>&1; c=$?
  log "$tag rc=$c: $(grep -E '^qwen4-spec|cases passed|rror' "$Q/$stem.log" | tail -1 | cut -c1-200)"
  g "$stem"
}
g before
E="$E0"; XE=""
run "K selftest" K "$F" selftest
for arm in hs r0; do
E="$E0"; [ $arm = hs ] && E="$E0 ASTRAL_Q4_EXPERTS_GGUF=$IQ"
XE=""
for r in 1 2; do
  for v in base new; do b=$F0; [ $v = new ] && b=$F
    run "B $arm a1 $v $r" "${arm}_a1_${v}_$r" "$b" qwen4-spec "$M" none "$Q/${arm}_a1_${v}_$r" --n 128 @"$QG/a1.ids"
    run "B $arm 65536 $v $r" "${arm}_L_${v}_$r" "$b" qwen4-spec "$M" none "$Q/${arm}_L_${v}_$r" --n 128 --capacity 67584 --tmax 1024 @"$R/doc_65536.ids"
  done
done
XE="ASTRAL_Q4_DRAFT=q8"
for v in base new; do b=$F0; [ $v = new ] && b=$F
  for p in a1 a3; do run "S $arm $p $v" "${arm}_S_${p}_$v" "$b" qwen4-spec "$M" "$D" "$Q/${arm}_S_${p}_$v" --n 192 @"$QG/$p.ids"; done
  run "S $arm L $v" "${arm}_SL_$v" "$b" qwen4-spec "$M" "$D" "$Q/${arm}_SL_$v" --n 256 --capacity 206848 @"$QG/doc_204800.ids"
done
done
g after
python3 -IB - "$Q" > "$Q/cmp.txt" 2>&1 <<'PY'
import json, os, sys
q = sys.argv[1]
def ld(s):
    try: return json.load(open(os.path.join(q, s + ".json")))["plain"]
    except (OSError, ValueError, KeyError): return None
for a, c, r in ((a, c, r) for a in ("hs", "r0") for c in ("a1", "L") for r in (1, 2)):
        b, n = ld("%s_%s_base_%d" % (a, c, r)), ld("%s_%s_new_%d" % (a, c, r))
        c = a + " " + c
        if not b or not n: print(c, r, "MISSING"); continue
        f = lambda p: "prefill_s %.2f decode_ms %.3f" % (p["prefill_ms"] / 1e3, p["decode_ms"] / p["steps"])
        print(c, r, "base", f(b), "| new", f(n), "| tokens", "EQUAL" if b["tokens"] == n["tokens"] else "DIFFER")
for s in ("%s_%s" % (a, s) for a in ("hs", "r0") for s in ("S_a1", "S_a3", "SL")):
    try: b, n = (json.load(open(os.path.join(q, "%s_%s.json" % (s, v)))) for v in ("base", "new"))
    except (OSError, ValueError): print(s, "MISSING"); continue
    f = lambda j: "prefill_s %.2f spec_ms %.3f rounds %d" % (j["plain"]["prefill_ms"] / 1e3, j["spec"]["decode_ms"] / (len(j["spec"]["tokens"]) - 1), len(j["spec"]["rounds"]))
    print(s, "base", f(b), "| new", f(n), "| tokens", "EQUAL" if b["spec"]["tokens"] == n["spec"]["tokens"] else "DIFFER")
PY
log "cmp: $(tr '\n' ';' < "$Q/cmp.txt" | cut -c1-400)"
log "SMOKE_DONE"
