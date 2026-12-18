#!/usr/bin/env bash
# Q4-17R L2 weight read-ahead smoke (exploration only, no verdict). F = fork $2 (ASTRAL_Q4_AHEAD opt-in; reads only, outputs must
# equal base 94122c5). H-S (ka + IQ3_S) throughout. Non-timed precheck + build of scratch/q4r_ahead.bundle; then
#   B   plain, a1 --n 128 and 65,536 tmax 1024 --n 128, x2 interleaved: base, F off, F with 16 / 32 / 48 blocks
#   S   DFlash2 (DRAFT=q8) a1 / a3 --n 192 and 204,800 tmax 1024 --n 256: base, F 32, and F with B's best block count
# Every token list must equal base's (C0).
# usage (from $LAB): (setsid bash scratch/q4_ahead_smoke.sh <package commit> <F commit, full> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/ahead_smoke"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; F0="$LAB/runs/q4/bin/astral-q4-94122c59"
QG="$LAB/runs/queue_20261207g"; R="$LAB/runs/q4/q417f_smoke"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
log "package $PC; F $FC; starting"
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
cfg() { case $1 in base) echo "$F0|";; off) echo "$F|";; *) echo "$F|ASTRAL_Q4_AHEAD=$1";; esac; }
g before
for r in 1 2; do
  for v in base off 16 32 48; do IFS='|' read -r b xe <<< "$(cfg $v)"
    run "B a1 $v $r" "a1_${v}_$r" "$b" "$xe" qwen4-spec "$M" none "$Q/a1_${v}_$r" --n 128 @"$QG/a1.ids"
    run "B 65536 $v $r" "L_${v}_$r" "$b" "$xe" qwen4-spec "$M" none "$Q/L_${v}_$r" --n 128 --capacity 67584 --tmax 1024 @"$R/doc_65536.ids"
  done
done
best=$(python3 -IB - "$Q" <<'PY'
import json, os, sys
q = sys.argv[1]; best = (9e9, "32")
for v in ("16", "32", "48"):
    s = 0.0
    for c in ("a1", "L"):
        for r in (1, 2):
            try: p = json.load(open(os.path.join(q, "%s_%s_%d.json" % (c, v, r))))["plain"]; s += p["decode_ms"] / p["steps"]
            except (OSError, ValueError, KeyError): s += 1e6
    best = min(best, (s, v))
print(best[1])
PY
)
log "B best blocks: $best"
SV="base 32"; [ "$best" != 32 ] && SV="$SV $best"
for v in $SV; do IFS='|' read -r b xe <<< "$(cfg $v)"; xe="$xe ASTRAL_Q4_DRAFT=q8"
  for p in a1 a3; do run "S $p $v" "S_${p}_$v" "$b" "$xe" qwen4-spec "$M" "$D" "$Q/S_${p}_$v" --n 192 --tmax 1024 @"$QG/$p.ids"; done
  run "S L $v" "SL_$v" "$b" "$xe" qwen4-spec "$M" "$D" "$Q/SL_$v" --n 256 --capacity 206848 --tmax 1024 @"$QG/doc_204800.ids"
done
g after
python3 -IB - "$Q" > "$Q/cmp.txt" 2>&1 <<'PY'
import json, os, sys
q = sys.argv[1]
def ld(s):
    try: return json.load(open(os.path.join(q, s + ".json")))
    except (OSError, ValueError): return None
for c in ("a1", "L"):
    for r in (1, 2):
        b = ld("%s_base_%d" % (c, r))
        for v in ("base", "off", "16", "32", "48"):
            j = ld("%s_%s_%d" % (c, v, r))
            if not j or not b: print(c, r, v, "MISSING"); continue
            p = j["plain"]
            print(c, r, "%-4s" % v, "prefill_s %.2f decode_ms %.3f" % (p["prefill_ms"] / 1e3, p["decode_ms"] / p["steps"]), "tokens", "EQUAL" if p["tokens"] == b["plain"]["tokens"] else "DIFFER")
for s in ("S_a1", "S_a3", "SL"):
    b = ld(s + "_base")
    for v in ("base", "32", "16", "48"):
        j = ld("%s_%s" % (s, v))
        if not j: continue
        if not b: print(s, v, "NO BASE"); continue
        print(s, "%-4s" % v, "prefill_s %.2f spec_ms %.3f rounds %d" % (j["spec"]["prefill_ms"] / 1e3, j["spec"]["decode_ms"] / (len(j["spec"]["tokens"]) - 1), len(j["spec"]["rounds"])),
              "tokens", "EQUAL" if j["spec"]["tokens"] == b["spec"]["tokens"] and j["spec"]["equal_to_plain"] else "DIFFER")
PY
log "cmp: $(tr '\n' ';' < "$Q/cmp.txt" | cut -c1-600)"
log "SMOKE_DONE"
