#!/usr/bin/env bash
# Q4-21 step 4c (exploration only, no verdict): how much consecutive queries' QSA kept blocks overlap (the case for sharing K / V
# loads across queries in the sparse attention). qwen4-gpu --dump-layers 3,39 --kept-only on doc_131072 (h7, binary 378b344e),
# then for groups of G = 4 .. 128 consecutive queries past position 32,768: union of kept blocks / 512, and the share of a
# query's blocks also kept by the previous query. Then runs scratch/q4_pf_attr2.sh.
# usage (from $LAB): (setsid bash scratch/q4_kept_ovl.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/kept_ovl"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
F="$LAB/runs/q4/bin/astral-q4-378b344e"; QG="$LAB/runs/queue_20261207g"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
while pgrep -f "q4_at_smok[e].sh" > /dev/null; do sleep 30; done
export CUDA_MODULE_LOADING=EAGER
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
E="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_EXPERTS_GGUF=$IQ ASTRAL_Q4_DENSE_MMA=f16 ASTRAL_Q8_WARP_ROWS=4 ASTRAL_Q4_FAST_SMALL=1"
g before
[ "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)" -lt 1024 ] || { log "GPU busy"; exit 1; }
env $E timeout 3600 "$F" qwen4-gpu "$M" "$Q/R" --capacity 131072 --tmax 1024 --dump-layers 3,39 --kept-only @"$QG/doc_131072.ids" > "$Q/R.log" 2>&1
log "R rc=$?: $(tail -1 "$Q/R.log" | cut -c1-160)"; g R
nice -n 19 "$LAB/venv/bin/python" -I - "$Q" > "$Q/ovl.txt" 2>&1 <<'PY'
import sys, os
import numpy as np
q = sys.argv[1]
for L in (3, 39):
    p = os.path.join(q, "R.L%d.kept.u32" % L)
    if not os.path.exists(p): print("L", L, "MISSING"); continue
    a = np.fromfile(p, dtype=np.uint32)
    lists, i = [], 0
    while i < len(a):
        n = int(a[i]); lists.append(a[i + 1:i + 1 + n]); i += 1 + n
    print("L%d tokens %d, kept per token at the end %d" % (L, len(lists), len(lists[-1])))
    for start in (32768, 98304, 126976):
        sel = lists[start:start + 4096]
        prev = [len(np.intersect1d(sel[j], sel[j - 1], assume_unique=True)) / max(1, len(sel[j])) for j in range(1, len(sel), 7)]
        out = "  from %6d: prev-overlap mean %.3f p10 %.3f" % (start, np.mean(prev), np.percentile(prev, 10))
        for G in (4, 8, 16, 32, 64, 128):
            us = [len(np.unique(np.concatenate(sel[k:k + G]))) / np.mean([len(x) for x in sel[k:k + G]]) for k in range(0, len(sel) - G + 1, max(G, 64))]
            out += "; G%d union x%.2f" % (G, np.mean(us))
        print(out)
PY
log "OVL done"
rm -f "$Q"/R.L*.kept.u32
g after
bash scratch/q4_pf_attr2.sh
