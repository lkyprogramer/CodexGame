#!/usr/bin/env bash
# Q4-21 step 32 diagnosis (no verdict): P6 (v3.0.297) failed G8 (a) only: spec decode ms per round +3.6% with equal round counts.
# Order check: the P6 G8 runs (S a1 a2 a3 l, L 204,800) for h12b and h11b, round 1 h12b first, round 2 h11b first.
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/s8p_order"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=87624438debd84f21e2fe70476f82589b6cd15f5
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; E7="$LAB/runs/queue_20261207e"; QG="$LAB/runs/queue_20261207g"; PY="$LAB/venv/bin/python"
CORPUS="$LAB/runs/t17/inputs/corpus.txt"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
log "package $PC; F $FC"
[ -x "$F" ] || { log "no binary $F"; exit 1; }
grep -E "/(e1\.jobs|lb|lb200)\.jsonl$" "$E7/inputs.sha256" | sha256sum -c --quiet - || { log "M2a jobs changed"; exit 1; }
log "binary $(sha256sum "$F" | cut -c1-16); IQ $(stat -c %s "$IQ") bytes"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" > /dev/null; log "page cache: read in $(( $(date +%s) - t0 )) s"
export CUDA_MODULE_LOADING=EAGER
for v in $(compgen -v ASTRAL_); do unset "$v"; done
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
HK="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_EXPERTS_GGUF=$IQ ASTRAL_Q4_DENSE_MMA=f16 ASTRAL_Q8_WARP_ROWS=4 ASTRAL_Q4_AHEAD=16 ASTRAL_Q4_AHEAD_V=0 ASTRAL_Q4_FAST_SMALL=1 ASTRAL_Q4_AHEAD_UP=1 ASTRAL_Q4_GRAPH=2"
H8="$HK ASTRAL_Q4_TMAX=2048 ASTRAL_Q4_ATTN_MMA=1 ASTRAL_Q4_HC_MMA=1 ASTRAL_Q4_P1_ROUTER=1 ASTRAL_Q4_IDX_MMA=1 ASTRAL_GDN_R8=1 ASTRAL_Q4_GEMM_L=1 ASTRAL_Q4_MOE_NOREP=1 ASTRAL_Q4_HC_FUSE=1"
H9="$H8 ASTRAL_Q4_BF16_L=1 ASTRAL_Q4_HC_IRMS=1 ASTRAL_Q4_PF_OVERLAP=1"
H10="$H9 ASTRAL_Q4_DENSE_S8=1 ASTRAL_Q4_IQ_S8=1 ASTRAL_Q4_TOPK2=1 ASTRAL_Q4_IQ_T128=1"
H11="$H10 ASTRAL_Q4_BF16_M=1 ASTRAL_Q4_ATTN_NS=4 ASTRAL_Q4_SWQ8=1"
NEW="ASTRAL_Q4_SCRATCH_ALIAS=1 ASTRAL_Q4_TMAX=4096"
SD="ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_DRAFT_FLOOR=0.35"
armenv() { case $1 in h11ad) echo "$H11 $SD" ;; h12ad) echo "$H11 $SD ASTRAL_Q4_SCRATCH_ALIAS=1 ASTRAL_Q4_TMAX=4096" ;; *) echo "" ;; esac; }
tm() { case $1 in h12*) echo 4096 ;; *) echo 2048 ;; esac; }
run() {  # tag, stem, arm, astral words...
  local tag=$1 stem=$2 a=$3 used S c; shift 3
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return; }
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  env $(armenv "$a") ASTRAL_SPEC_HASH=1 timeout 5400 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(grep -E '^qwen4-spec|^xm-score|cases passed|replay bitwise|rror' "$Q/$stem.log" | tail -1 | cut -c1-200)"
  g "$stem"
}
g before
for r in 1 2; do
  if [ $r = 1 ]; then o="h12ad h11ad"; else o="h11ad h12ad"; fi
  for p in a1 a2 a3 l; do for a in $o; do
    run "S $p $a $r" "S_${p}_${a}_$r" $a qwen4-spec "$M" "$D" "$Q/S_${p}_${a}_$r" --n 192 --tmax $(tm $a) @"$QG/$p.ids"
  done; done
  for a in $o; do
    run "L 204800 $a $r" "L_${a}_$r" $a qwen4-spec "$M" "$D" "$Q/L_${a}_$r" --n 256 --capacity 206848 --tmax $(tm $a) @"$QG/doc_204800.ids"
  done
done
g after
python3 -IB - "$Q" > "$Q/cmp.txt" 2>&1 <<'PY'
import json, os, sys
q = sys.argv[1]
tot = {}
for r in (1, 2):
    for p in ("S_a1", "S_a2", "S_a3", "S_l", "L"):
        row = []
        for a in ("h12ad", "h11ad"):
            n = ("S_%s_%s_%d" % (p[2:], a, r)) if p != "L" else ("L_%s_%d" % (a, r))
            try:
                j = json.load(open(os.path.join(q, n + ".json")))["spec"]
                t = tot.setdefault((a, r), [0.0, 0]); t[0] += j["decode_ms"]; t[1] += len(j["rounds"])
                row.append("%s %.3f ms/round (%d)" % (a, j["decode_ms"] / len(j["rounds"]), len(j["rounds"])))
            except (OSError, ValueError, KeyError) as e: row.append("%s missing" % a)
        print("r%d %-5s %s" % (r, p, " | ".join(row)))
for r in (1, 2):
    a, b = tot.get(("h12ad", r)), tot.get(("h11ad", r))
    if a and b: print("round %d (%s first): h12b %.3f vs h11b %.3f ms/round (%+.1f%%)" % (r, "h12b" if r == 1 else "h11b", a[0] / a[1], b[0] / b[1], (a[0] / a[1] / (b[0] / b[1]) - 1) * 100))
a = [tot[("h12ad", r)] for r in (1, 2) if ("h12ad", r) in tot]; b = [tot[("h11ad", r)] for r in (1, 2) if ("h11ad", r) in tot]
if len(a) == 2 and len(b) == 2:
    x, y = sum(v[0] for v in a) / sum(v[1] for v in a), sum(v[0] for v in b) / sum(v[1] for v in b)
    print("both orders: h12b %.3f vs h11b %.3f ms/round (%+.1f%%)" % (x, y, (x / y - 1) * 100))
PY
log "DIAG_DONE"
