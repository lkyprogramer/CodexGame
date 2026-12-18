#!/usr/bin/env bash
# Q4-21 P2 diagnosis (exploration only, no verdict). P2 (v3.0.283) failed G8 (spec decode +1.3 .. +4.2% vs H7b) and G6 (2,252 MiB
# free at tmax 4096, 3,794 at 2048). Same binary as P2 (ba6f4a3c, already built). Spec decode ms per token of S a1 / a3, 3 rounds
# interleaved, arms h7 (tmax 1024, no Q4-21 option) / o1 (1024 + the seven options) / t4 (4096, none) / h8 (4096 + options);
# then cold prefill of doc 131,072 / 204,800 x2 at tmax 1024 / 2048 with the options.
# usage (from $LAB): (setsid bash scratch/q4_p2_diag.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/p2_diag"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
FC=ba6f4a3c95c3b72278593c435e6b3b0f7a33bfeb
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; E7="$LAB/runs/queue_20261207e"; QG="$LAB/runs/queue_20261207g"; PY="$LAB/venv/bin/python"
CORPUS="$LAB/runs/t17/inputs/corpus.txt"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
while pgrep -f "q4_hf_smok[e].sh" > /dev/null; do sleep 60; done
log "F $FC"
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX ASTRAL_Q4_PROFILE ASTRAL_Q4_DENSE_KEEP ASTRAL_Q4_ARENA ASTRAL_Q4_DRAFT ASTRAL_SPEC_LOG ASTRAL_SAMPLE ASTRAL_Q4_IDX_ROWS ASTRAL_Q4_SPARSE_G ASTRAL_GDN_TWOPASS ASTRAL_Q4_DENSE_MMA ASTRAL_Q4_PLE_READERS ASTRAL_Q4_EXPERTS_GGUF ASTRAL_Q4_IQ_MMA ASTRAL_Q4_AHEAD ASTRAL_Q4_AHEAD_V ASTRAL_Q4_AHEAD_MB ASTRAL_Q8_WARP_ROWS ASTRAL_Q8_WARP_ROWS_MIN_N ASTRAL_Q4_DRAFT_FLOOR ASTRAL_Q4_REUSE ASTRAL_SPEC_CHANCE ASTRAL_Q4_HC_Q8 ASTRAL_GEMV_NARROW ASTRAL_Q4_FAST_SMALL ASTRAL_Q4_AHEAD_UP ASTRAL_GEMV_ILP ASTRAL_Q4_GRAPH ASTRAL_Q4_ATTN_MMA ASTRAL_Q4_HC_MMA ASTRAL_Q4_P1_ROUTER ASTRAL_Q4_IDX_MMA ASTRAL_GDN_R8 ASTRAL_Q4_GEMM_L ASTRAL_Q4_MOE_NOREP ASTRAL_Q4_HC_FUSE
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
HK="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_EXPERTS_GGUF=$IQ ASTRAL_Q4_DENSE_MMA=f16 ASTRAL_Q8_WARP_ROWS=4 ASTRAL_Q4_AHEAD=16 ASTRAL_Q4_AHEAD_V=0 ASTRAL_Q4_FAST_SMALL=1 ASTRAL_Q4_AHEAD_UP=1 ASTRAL_Q4_GRAPH=2"
OP="ASTRAL_Q4_ATTN_MMA=1 ASTRAL_Q4_HC_MMA=1 ASTRAL_Q4_P1_ROUTER=1 ASTRAL_Q4_IDX_MMA=1 ASTRAL_GDN_R8=1 ASTRAL_Q4_GEMM_L=1 ASTRAL_Q4_MOE_NOREP=1"
SD="ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_DRAFT_FLOOR=0.35"
armenv() { case $1 in h7) echo "$HK ASTRAL_Q4_TMAX=1024 $SD" ;; o1) echo "$HK ASTRAL_Q4_TMAX=1024 $OP $SD" ;; t4) echo "$HK ASTRAL_Q4_TMAX=4096 $SD" ;; h8) echo "$HK ASTRAL_Q4_TMAX=4096 $OP $SD" ;; p1) echo "$HK ASTRAL_Q4_TMAX=1024 $OP" ;; p2) echo "$HK ASTRAL_Q4_TMAX=2048 $OP" ;; esac; }
run() {  # tag, stem, arm, astral words...
  local tag=$1 stem=$2 a=$3 used S c; shift 3
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return; }
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  env $(armenv "$a") timeout 5400 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(grep -E '^qwen4-spec|^xm-score|cases passed|rror' "$Q/$stem.log" | tail -1 | cut -c1-200)"
  g "$stem"
}
g before
for r in 1 2 3; do for a in h7 o1 t4 h8; do tm=$([ $a = t4 -o $a = h8 ] && echo 4096 || echo 1024); for p in a1 a3; do
  run "S $p $a $r" "S_${p}_${a}_$r" $a qwen4-spec "$M" "$D" "$Q/S_${p}_${a}_$r" --n 192 --tmax $tm @"$QG/$p.ids"
done; done; done
for r in 1 2; do for a in p1 p2; do tm=$([ $a = p1 ] && echo 1024 || echo 2048); for n in doc_131072 doc_204800; do
  run "T $n $a $r" "T_${n}_${a}_$r" $a qwen4-spec "$M" none "$Q/T_${n}_${a}_$r" --n 2 --capacity 206848 --tmax $tm @"$QG/$n.ids"
done; done; done
g after
python3 -IB - "$Q" > "$Q/diag.txt" 2>&1 <<'PY'
import json, os, sys, statistics as S
q = sys.argv[1]
def load(p):
    try: return json.load(open(p))
    except (OSError, ValueError): return None
for p in ("a1", "a3"):
    for a in ("h7", "o1", "t4", "h8"):
        v = [load(os.path.join(q, "S_%s_%s_%d.json" % (p, a, r))) for r in (1, 2, 3)]
        ms = [j["spec"]["decode_ms"] / (len(j["spec"]["tokens"]) - 1) for j in v if j]
        print("S %s %s spec ms/token %s median %.3f" % (p, a, " ".join("%.3f" % x for x in ms), S.median(ms) if ms else -1))
for a in ("p1", "p2"):
    for n in ("doc_131072", "doc_204800"):
        v = [load(os.path.join(q, "T_%s_%s_%d.json" % (n, a, r))) for r in (1, 2)]
        print("T %s %s prefill ms %s" % (n, a, " ".join("%.0f" % j["plain"]["prefill_ms"] for j in v if j)))
PY
log "diag: $(tr '\n' '|' < "$Q/diag.txt")"
log "DIAG_DONE"
