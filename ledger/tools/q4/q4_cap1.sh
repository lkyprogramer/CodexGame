#!/usr/bin/env bash
# Q4-17Q capacity use C1 (exploration only, no verdict; v3.0.257): H-S frees ~5 GiB at 200K + DFlash2; spend it on the prefill
# tile. Binary F (arg 2, H2c step 4). H-S + DFlash2 Q8 (kad + IQ3_S), L 204,800 --n 256 at --tmax 128 (default), 256, 512, 768,
# 1024: prefill s, spec ms, peak MiB (nvidia-smi), free at end (json); then R0 (kad) at 128 for reference. Spec tokens must equal
# the tmax 128 run's (prefill tiling is meant not to change outputs [待验证]).
# usage (from $LAB): (setsid bash scratch/q4_cap1.sh <package commit> <binary path> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/cap1"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; F=${2:?binary}
QG="$LAB/runs/queue_20261207g"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
log "package $PC; F $F $(sha256sum "$F" | cut -c1-16)"
for _ in $(seq 1 240); do pgrep -f "scratch/q4_h2c_ka[b].sh" > /dev/null || break; sleep 30; done
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX ASTRAL_Q4_PROFILE ASTRAL_Q4_DENSE_KEEP ASTRAL_Q4_ARENA ASTRAL_Q4_DRAFT ASTRAL_SPEC_LOG ASTRAL_SAMPLE ASTRAL_Q4_IDX_ROWS ASTRAL_Q4_SPARSE_G ASTRAL_GDN_TWOPASS ASTRAL_Q4_DENSE_MMA ASTRAL_Q4_PLE_READERS ASTRAL_Q4_EXPERTS_GGUF ASTRAL_Q4_IQ_MMA
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
K="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8"
run() {  # stem, env, astral words...
  local stem=$1 e=$2 used S c; shift 2
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$stem rc=98: GPU busy ($used MiB used)"; return; }
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  env $e timeout 3600 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$stem rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(grep -E '^qwen4-spec|rror' "$Q/$stem.log" | tail -1 | cut -c1-160)"
  g "$stem"
}
g before
for t in 128 256 512 768 1024; do
  run "hs_t$t" "$K ASTRAL_Q4_EXPERTS_GGUF=$IQ" qwen4-spec "$M" "$D" "$Q/hs_t$t" --n 256 --capacity 206848 --tmax $t @"$QG/doc_204800.ids"
done
run r0_t128 "$K" qwen4-spec "$M" "$D" "$Q/r0_t128" --n 256 --capacity 206848 --tmax 128 @"$QG/doc_204800.ids"
g after
python3 -IB - "$Q" > "$Q/cmp.txt" 2>&1 <<'PY'
import json, os, sys
q = sys.argv[1]
def ld(s):
    try: return json.load(open(os.path.join(q, s + ".json")))
    except (OSError, ValueError): return None
ref = ld("hs_t128")
for s in ("hs_t128", "hs_t256", "hs_t512", "hs_t768", "hs_t1024", "r0_t128"):
    j = ld(s)
    if not j: print(s, "MISSING"); continue
    fe = (j["memory"]["total"] - {x["mark"]: x["used"] for x in j["memory"]["used"]}["end"]) / 2**20
    try: pk = max(int(l) for l in open(os.path.join(q, s + ".mem")) if l.strip().isdigit())
    except (OSError, ValueError): pk = -1
    same = "-" if s.startswith("r0") or not ref else ("EQUAL" if j["spec"]["tokens"] == ref["spec"]["tokens"] else "DIFFER")
    print("%-9s prefill_s %7.2f spec_ms %.3f rounds %d peak %d MiB free_end %.0f MiB tokens_vs_t128 %s" % (s, j["plain"]["prefill_ms"] / 1e3,
          j["spec"]["decode_ms"] / (len(j["spec"]["tokens"]) - 1), len(j["spec"]["rounds"]), pk, fe, same))
PY
log "CAP_DONE"
