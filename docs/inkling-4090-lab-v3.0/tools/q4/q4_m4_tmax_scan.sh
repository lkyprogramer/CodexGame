#!/usr/bin/env bash
# M4 step 0b: tmax scan (exploration only, no verdict; v3.0.243). The P1 prefill profile (Q4-17f smoke, R stage) put
# 37 – 41% of prefill kernel time in the NVFP4 expert GEMM, which streams every expert once per launch (~780 GB/s at
# tmax 128). Larger launches reuse each expert's weights across more tokens. This scan measures, on F = the Q4-17f
# binary (fork 74605e1), arm ka (k + ASTRAL_Q4_ARENA=1) and kad (ka + ASTRAL_Q4_DRAFT=q8, DFlash2):
#   T  plain only (draft none), --n 16: 8,192 and 65,536 (the R stage's T17 prefixes) at tmax 128 / 256 / 512 / 1024;
#      204,800 (capacity 206,848) at tmax 512 / 1024
#   D  kad with DFlash2 at 204,800 (capacity 206,848), --n 64, tmax 256 / 512: does it fit, how much is left
#   N  nsys (cuda trace, no sampling) of 65,536 plain at tmax 1024: the new composition
#   C  per length, plain tokens at each tmax against tmax 128 (the launch partition is the only change; equal tokens
#      are reported, not required: P1 sums may differ across partitions)
# qwen4-spec accepts --tmax 1..=1024. One GPU job at a time, guard before and after each, nvidia-smi memory every
# 100 ms, CUDA_MODULE_LOADING=EAGER, other ASTRAL_ switches unset. Waits (up to 3 h) for q4_17f_smoke.sh to end.
# usage (from $LAB): (setsid bash scratch/q4_m4_tmax_scan.sh <package commit> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/m4_tmax_scan"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}
F="$LAB/runs/q4/bin/astral-q4-74605e1f"; R="$LAB/runs/q4/q417f_smoke"; LD="$LAB/runs/q4/longdoc_t17"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
cd "$LAB" || exit 1
log "package $PC; F $(sha256sum "$F" | cut -c1-16); waiting for q4_17f_smoke.sh"
for _ in $(seq 1 360); do pgrep -f "scratch/q4_17f_smoke\.sh" > /dev/null || break; sleep 30; done
pgrep -f "scratch/q4_17f_smoke\.sh" > /dev/null && { log "smoke still running"; exit 1; }
for n in 8192 65536; do [ "$(wc -w < "$R/doc_$n.ids")" -eq "$n" ] || { log "doc_$n.ids has the wrong length"; exit 1; }; done
[ "$(wc -w < "$LD/doc_204800.ids")" -eq 204800 ] || { log "doc_204800.ids has the wrong length"; exit 1; }
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX ASTRAL_Q4_PROFILE ASTRAL_Q4_DENSE_KEEP ASTRAL_Q4_ARENA ASTRAL_Q4_DRAFT
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
K="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_ARENA=1"
run() {  # tag, file stem, arm (ka | kad), nsys (0 | 1), astral words...
  local tag=$1 stem=$2 arm=$3 ns=$4 used S c e; shift 4
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return; }
  case $arm in ka) e="$K" ;; kad) e="$K ASTRAL_Q4_DRAFT=q8" ;; esac
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  if [ "$ns" = 1 ]; then
    env $e timeout 3600 nsys profile --trace=cuda --sample=none --cpuctxsw=none --force-overwrite true -o "$Q/$stem" "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
  else
    env $e timeout 3600 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
  fi
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(grep -E '^qwen4-spec|rror' "$Q/$stem.log" | tail -1 | cut -c1-200)"
  g "$stem"
}
g before
for n in 8192 65536; do
  for t in 128 256 512 1024; do
    run "T $n tmax $t" "T_${n}_t$t" ka 0 qwen4-spec "$M" none "$Q/T_${n}_t$t" --n 16 --capacity $((n + 2048)) --tmax $t @"$R/doc_$n.ids"
  done
done
for t in 512 1024; do
  run "T 204800 tmax $t" "T_204800_t$t" ka 0 qwen4-spec "$M" none "$Q/T_204800_t$t" --n 16 --capacity 206848 --tmax $t @"$LD/doc_204800.ids"
done
for t in 256 512; do
  run "D 204800 tmax $t" "D_204800_t$t" kad 0 qwen4-spec "$M" "$D" "$Q/D_204800_t$t" --n 64 --capacity 206848 --tmax $t @"$LD/doc_204800.ids"
done
run "N 65536 tmax 1024" N_65536_t1024 ka 1 qwen4-spec "$M" none "$Q/N_65536_t1024" --n 2 --capacity 67584 --tmax 1024 @"$R/doc_65536.ids"
g after
nice -n 19 nsys stats --report cuda_gpu_kern_sum --format csv --output "$Q/kern_65536_t1024" "$Q/N_65536_t1024.nsys-rep" > "$Q/stats.log" 2>&1
log "nsys stats rc=$?"
python3 -I - "$Q" "$LAB/runs/q4/q417de_smoke/W_204800_ka.json" > "$Q/scan.txt" 2>&1 <<'PY'
import json, os, sys
q, w = sys.argv[1:3]
def load(p):
    try:
        return json.load(open(p))
    except (OSError, ValueError):
        return None
for n, ts in ((8192, (128, 256, 512, 1024)), (65536, (128, 256, 512, 1024)), (204800, (512, 1024))):
    base = load(w) if n == 204800 else load(os.path.join(q, "T_%d_t128.json" % n))
    for t in ts:
        a = load(os.path.join(q, "T_%d_t%d.json" % (n, t)))
        if a is None:
            print(n, t, "MISSING"); continue
        m = a["memory"]; u = {x["mark"]: x["used"] for x in m["used"]}
        k = len(a["plain"]["tokens"])
        eq = base is not None and a["plain"]["tokens"][:k] == base["plain"]["tokens"][:k]
        print(n, "tmax", t, "prefill_s %.2f" % (a["plain"]["prefill_ms"] / 1e3), "decode_ms %.3f" % (a["plain"]["decode_ms"] / a["plain"]["steps"]),
              "free_end_MiB %.1f" % ((m["total"] - u["end"]) / 2**20), "workspace_est_MiB %.1f" % (m.get("workspace_estimate", 0) / 2**20),
              "tokens_equal_t128" if eq else "tokens_DIFFER_t128", "ledger", m["ledger_match"])
for t in (256, 512):
    a = load(os.path.join(q, "D_204800_t%d.json" % t))
    if a is None:
        print("D 204800 tmax", t, "MISSING (did not fit?)"); continue
    m = a["memory"]; u = {x["mark"]: x["used"] for x in m["used"]}
    s = a["spec"]
    print("D 204800 tmax", t, "free_end_MiB %.1f" % ((m["total"] - u["end"]) / 2**20), "prefill_s %.2f" % (a["plain"]["prefill_ms"] / 1e3),
          "spec_ms %.3f" % (s["decode_ms"] / (len(s["tokens"]) - 1)), "rounds", len(s["rounds"]), "equal_to_plain", s["equal_to_plain"])
PY
log "scan: $(wc -l < "$Q/scan.txt") lines"
log "SCAN_DONE"
