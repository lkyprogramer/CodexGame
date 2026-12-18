#!/usr/bin/env bash
# Q4-19b smoke (exploration only, no verdict): h5 + FAST_SMALL vs + ASTRAL_Q4_AHEAD_UP=1 (read-ahead blocks 12, 16, 8; the same bits).
#   P   plain a1 and 65,536 (--n 256), 2 rounds; tokens must equal base
#   S   spec a1 a3 l (--n 512) and 204,800 (--n 256) for base, up
# usage (from $LAB): (setsid bash scratch/q4_u_smoke.sh <package commit> <F commit, full> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/u_smoke"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; F0="$LAB/runs/q4/bin/astral-q4-94122c59"
QG="$LAB/runs/queue_20261207g"; R="$LAB/runs/q4/q417f_smoke"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
log "package $PC; F $FC; starting"
git -C src/astral fetch -q "$LAB/scratch/q4r_u.bundle" +q4-m0:refs/heads/q4-m0; sleep 2
bash scratch/q4_precheck.sh "$LAB/scratch/q4r_u.bundle" "$FC" "$Q/precheck" > "$Q/precheck.out" 2>&1
log "precheck rc=$?: $(grep -E '^(fmt|clippy|diag)' "$Q/precheck/precheck.txt" 2>/dev/null | tr '\n' ' ')"
bash scratch/safe_io.sh || { log "timing phase: not building"; exit 1; }
B() { CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" \
      CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" nice -n 19 "$@"; }
( cd src/q4m0 && [ "$(git rev-parse HEAD)" = "$FC" ] && B cargo build --release -j 2 -p astral-cli > "$Q/build.log" 2>&1 \
    && cp -p "$LAB/build/q4m0-target/release/astral" "$F" ) || { log "build failed (build.log)"; exit 1; }
log "built $(sha256sum "$F" | cut -c1-16)"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" > /dev/null; log "page cache: read in $(( $(date +%s) - t0 )) s"
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX ASTRAL_Q4_PROFILE ASTRAL_Q4_DENSE_KEEP ASTRAL_Q4_ARENA ASTRAL_Q4_DRAFT ASTRAL_SPEC_LOG ASTRAL_SAMPLE ASTRAL_Q4_IDX_ROWS ASTRAL_Q4_SPARSE_G ASTRAL_GDN_TWOPASS ASTRAL_Q4_DENSE_MMA ASTRAL_Q4_PLE_READERS ASTRAL_Q4_EXPERTS_GGUF ASTRAL_Q4_IQ_MMA ASTRAL_Q4_AHEAD ASTRAL_Q4_AHEAD_MB ASTRAL_Q4_AHEAD_V ASTRAL_Q8_WARP_ROWS ASTRAL_Q4_DRAFT_FLOOR ASTRAL_Q4_REUSE ASTRAL_Q4_HC_Q8 ASTRAL_GEMV_NARROW ASTRAL_Q4_FAST_SMALL ASTRAL_Q4_AHEAD_UP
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
X="ASTRAL_Q4_DENSE_MMA=f16 ASTRAL_Q4_TMAX=1024 ASTRAL_Q8_WARP_ROWS=4 ASTRAL_Q4_AHEAD=12 ASTRAL_Q4_AHEAD_V=0 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_DRAFT_FLOOR=0.35"
X="$X ASTRAL_Q4_FAST_SMALL=1"
vx() { case $1 in base) echo "" ;; up) echo "ASTRAL_Q4_AHEAD_UP=1" ;; up16) echo "ASTRAL_Q4_AHEAD_UP=1 ASTRAL_Q4_AHEAD=16" ;; up8) echo "ASTRAL_Q4_AHEAD_UP=1 ASTRAL_Q4_AHEAD=8" ;; esac; }
g before
for r in 1 2; do for v in base up up16 up8; do
  run "P a1 $v $r" "P_a1_${v}_$r" "$F" "$X $(vx $v)" qwen4-spec "$M" none "$Q/P_a1_${v}_$r" --n 256 --tmax 1024 @"$QG/a1.ids"
  run "P 65536 $v $r" "P_L_${v}_$r" "$F" "$X $(vx $v)" qwen4-spec "$M" none "$Q/P_L_${v}_$r" --n 256 --capacity 67584 --tmax 1024 @"$R/doc_65536.ids"
done; done
for v in base up; do
  for p in a1 a3 l; do run "S $p $v" "S_${p}_${v}" "$F" "$X $(vx $v)" qwen4-spec "$M" "$D" "$Q/S_${p}_${v}" --n 512 --tmax 1024 @"$QG/$p.ids"; done
  run "S 204800 $v" "S_SL_${v}" "$F" "$X $(vx $v)" qwen4-spec "$M" "$D" "$Q/S_SL_${v}" --n 256 --capacity 206848 --tmax 1024 @"$QG/doc_204800.ids"
done
g after
python3 -IB - "$Q" > "$Q/cmp.txt" 2>&1 <<'PY'
import json, os, sys
q = sys.argv[1]
def ld(s):
    try: return json.load(open(os.path.join(q, s + ".json")))
    except (OSError, ValueError): return None
for p in ("a1", "L"):
    for r in (1, 2):
        b = ld("P_%s_base_%d" % (p, r))
        for v in ("base", "up", "up16", "up8"):
            j = ld("P_%s_%s_%d" % (p, v, r))
            if not j or not b: print(p, v, r, "MISSING"); continue
            ms = lambda x: x["plain"]["decode_ms"] / x["plain"]["steps"]
            print("P %-3s %-4s r%d plain_ms %.3f (%+.1f%%) tokens %s" % (p, v, r, ms(j), (ms(j) / ms(b) - 1) * 100, "EQUAL" if j["plain"]["tokens"] == b["plain"]["tokens"] else "DIFFER"))
for p in ("a1", "a3", "l", "SL"):
    b = ld("S_%s_base" % p)
    for v in ("base", "up"):
        j = ld("S_%s_%s" % (p, v))
        if not j or not b: print("S", p, v, "MISSING"); continue
        ms = lambda x: x["spec"]["decode_ms"] / (len(x["spec"]["tokens"]) - 1)
        print("S %-3s %-4s spec_ms %.3f (%+.1f%%) rounds %d tokens %s plain %s" % (p, v, ms(j), (ms(j) / ms(b) - 1) * 100, len(j["spec"]["rounds"]),
              "EQUAL" if j["spec"]["equal_to_plain"] and j["spec"]["tokens"] == b["spec"]["tokens"] else "DIFFER", "EQUAL" if j["plain"]["tokens"] == b["plain"]["tokens"] else "DIFFER"))
PY
log "cmp: $(tr '\n' ';' < "$Q/cmp.txt" | cut -c1-600)"
log "SMOKE_DONE"
