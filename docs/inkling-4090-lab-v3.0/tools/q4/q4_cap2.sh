#!/usr/bin/env bash
# Q4-17Q capacity use C2 (exploration only, no verdict; v3.0.258): DFlash2 in BF16 (as released) instead of Q8_0 on H-S, which
# has the memory for it: acceptance (rounds) and spec ms. H-S, --tmax 1024: S a1 a2 a3 l --n 192 and L 204,800 --n 256, q8 then bf16.
# usage (from $LAB): (setsid bash scratch/q4_cap2.sh <package commit> <binary path> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/cap2"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; F=${2:?binary}
QG="$LAB/runs/queue_20261207g"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
log "package $PC; F $F $(sha256sum "$F" | cut -c1-16)"
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX ASTRAL_Q4_PROFILE ASTRAL_Q4_DENSE_KEEP ASTRAL_Q4_ARENA ASTRAL_Q4_DRAFT ASTRAL_SPEC_LOG ASTRAL_SAMPLE ASTRAL_Q4_IDX_ROWS ASTRAL_Q4_SPARSE_G ASTRAL_GDN_TWOPASS ASTRAL_Q4_DENSE_MMA ASTRAL_Q4_PLE_READERS ASTRAL_Q4_EXPERTS_GGUF ASTRAL_Q4_IQ_MMA
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
K="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_ARENA=1"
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
for dr in q8 bf16; do
  for p in a1 a2 a3 l; do run "${dr}_$p" "$K ASTRAL_Q4_DRAFT=$dr ASTRAL_Q4_EXPERTS_GGUF=$IQ" qwen4-spec "$M" "$D" "$Q/${dr}_$p" --n 192 --tmax 1024 @"$QG/$p.ids"; done
  run "${dr}_L" "$K ASTRAL_Q4_DRAFT=$dr ASTRAL_Q4_EXPERTS_GGUF=$IQ" qwen4-spec "$M" "$D" "$Q/${dr}_L" --n 256 --capacity 206848 --tmax 1024 @"$QG/doc_204800.ids"
done
g after
python3 -IB - "$Q" > "$Q/cmp.txt" 2>&1 <<'PY'
import json, os, sys
q = sys.argv[1]
def ld(s):
    try: return json.load(open(os.path.join(q, s + ".json")))
    except (OSError, ValueError): return None
for s in ("%s_%s" % (d, p) for p in ("a1", "a2", "a3", "l", "L") for d in ("q8", "bf16")):
    j = ld(s)
    if not j: print(s, "MISSING"); continue
    fe = (j["memory"]["total"] - {x["mark"]: x["used"] for x in j["memory"]["used"]}["end"]) / 2**20
    try: pk = max(int(l) for l in open(os.path.join(q, s + ".mem")) if l.strip().isdigit())
    except (OSError, ValueError): pk = -1
    o = ld(s.replace("bf16_", "q8_")) if s.startswith("bf16") else None
    same = "-" if not o else ("EQUAL" if j["spec"]["tokens"] == o["spec"]["tokens"] else "DIFFER")
    print("%-9s prefill_s %7.2f spec_ms %.3f rounds %d peak %d MiB free_end %.0f MiB tokens_vs_q8 %s" % (s, j["plain"]["prefill_ms"] / 1e3,
          j["spec"]["decode_ms"] / (len(j["spec"]["tokens"]) - 1), len(j["spec"]["rounds"]), pk, fe, same))
PY
log "CAP2_DONE"
