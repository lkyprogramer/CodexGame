#!/usr/bin/env bash
# Q4-21 step 24b (exploration only): nsys kernel attribution at doc 204,800 of h10b + BF16_M with and without ASTRAL_GDN_C8=1 on the
# s8g binary (s8g stopped after its timing showed no gain). usage (from $LAB): (setsid bash scratch/q4_s8g_attr.sh <F commit, full> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/s8g_attr"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
FC=${1:?F commit}; F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
QG="$LAB/runs/queue_20261207g"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
[ -x "$F" ] || { log "no binary $F"; exit 1; }
export CUDA_MODULE_LOADING=EAGER
for v in $(compgen -v ASTRAL_); do unset "$v"; done
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
HK="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_EXPERTS_GGUF=$IQ ASTRAL_Q4_DENSE_MMA=f16 ASTRAL_Q8_WARP_ROWS=4 ASTRAL_Q4_AHEAD=16 ASTRAL_Q4_AHEAD_V=0 ASTRAL_Q4_FAST_SMALL=1 ASTRAL_Q4_AHEAD_UP=1 ASTRAL_Q4_GRAPH=2"
H9="$HK ASTRAL_Q4_TMAX=2048 ASTRAL_Q4_ATTN_MMA=1 ASTRAL_Q4_HC_MMA=1 ASTRAL_Q4_P1_ROUTER=1 ASTRAL_Q4_IDX_MMA=1 ASTRAL_GDN_R8=1 ASTRAL_Q4_GEMM_L=1 ASTRAL_Q4_MOE_NOREP=1 ASTRAL_Q4_HC_FUSE=1 ASTRAL_Q4_BF16_L=1 ASTRAL_Q4_HC_IRMS=1 ASTRAL_Q4_PF_OVERLAP=1"
S8="ASTRAL_Q4_DENSE_S8=1 ASTRAL_Q4_IQ_S8=1 ASTRAL_Q4_TOPK2=1 ASTRAL_Q4_IQ_T128=1 ASTRAL_Q4_BF16_M=1"
SD="ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_DRAFT_FLOOR=0.35"
for arm in new c8; do
  x=""; [ $arm = c8 ] && x="ASTRAL_GDN_C8=1"
  n=doc_204800
if [ "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)" -lt 1024 ]; then
  env $H9 $S8 $x timeout 3600 nsys profile --trace=cuda --sample=none --cpuctxsw=none --export=sqlite --force-overwrite true -o "$Q/A_${arm}" "$F" qwen4-spec "$M" none "$Q/A_${arm}" --n 2 --capacity 206848 --tmax 2048 @"$QG/$n.ids" > "$Q/A_${arm}.log" 2>&1
  log "A $n rc=$?: $(grep -E '^qwen4-spec' "$Q/A_${arm}.log" | tail -1 | cut -c1-150)"; g "A_$arm"; rm -f "$Q/A_${arm}.nsys-rep"
  python3 -IB - "$Q/A_${arm}.sqlite" > "$Q/attr_$arm.txt" 2>&1 <<'PY'
import sqlite3, sys
c = sqlite3.connect(sys.argv[1])
rows = c.execute("select s.value, count(*), sum(k.end-k.start) from CUPTI_ACTIVITY_KIND_KERNEL k join StringIds s on k.shortName = s.id group by s.value").fetchall()
tot = sum(r[2] for r in rows); ra = c.execute("select min(start), max(end) from CUPTI_ACTIVITY_KIND_KERNEL").fetchone()
print("kernels %d, kernel ms %.0f, span ms %.0f" % (sum(r[1] for r in rows), tot / 1e6, (ra[1] - ra[0]) / 1e6))
for name, cnt, s in sorted(rows, key=lambda r: -r[2])[:30]:
    print("  %-36s calls %7d total %8.1f ms avg %8.1f us" % (name[:36], cnt, s / 1e6, s / cnt / 1e3))
PY
fi
done
log "ATTR_DONE"
