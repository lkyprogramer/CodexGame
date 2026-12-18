#!/usr/bin/env bash
# Q4-17Q NX-00 step 3 (exploration only): decode attribution under h5 + ASTRAL_Q4_FAST_SMALL=1 (binary fe71026).
# nsys (cuda trace, sqlite) of plain a1 --n 128 and spec a3 --n 192; every kernel by name x grid: calls, avg us, total ms, and the
# kernel time on the main stream vs the read-ahead lanes. usage: (setsid bash scratch/q4_attr3.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/attr3"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
F="$LAB/runs/q4/bin/astral-q4-fe710266"; QG="$LAB/runs/queue_20261207g"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX ASTRAL_Q4_PROFILE ASTRAL_Q4_DENSE_KEEP ASTRAL_Q4_ARENA ASTRAL_Q4_DRAFT ASTRAL_SPEC_LOG ASTRAL_SAMPLE ASTRAL_Q4_IDX_ROWS ASTRAL_Q4_SPARSE_G ASTRAL_GDN_TWOPASS ASTRAL_Q4_DENSE_MMA ASTRAL_Q4_PLE_READERS ASTRAL_Q4_EXPERTS_GGUF ASTRAL_Q4_IQ_MMA ASTRAL_Q4_AHEAD ASTRAL_Q4_AHEAD_V ASTRAL_Q4_AHEAD_MB ASTRAL_Q8_WARP_ROWS ASTRAL_Q4_DRAFT_FLOOR ASTRAL_Q4_REUSE ASTRAL_Q4_HC_Q8 ASTRAL_GEMV_NARROW ASTRAL_Q4_FAST_SMALL
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
E="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_EXPERTS_GGUF=$IQ ASTRAL_Q4_DENSE_MMA=f16 ASTRAL_Q4_TMAX=1024 ASTRAL_Q8_WARP_ROWS=4 ASTRAL_Q4_AHEAD=12 ASTRAL_Q4_AHEAD_V=0 ASTRAL_Q4_DRAFT_FLOOR=0.35 ASTRAL_Q4_FAST_SMALL=1"
g before
for c in "P none a1 128" "S $D a3 192"; do set -- $c
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$1 GPU busy"; continue; }
  env $E timeout 1800 nsys profile --trace=cuda --sample=none --cpuctxsw=none --export=sqlite --force-overwrite true -o "$Q/$1" "$F" qwen4-spec "$M" "$2" "$Q/$1" --n $4 --tmax 1024 @"$QG/$3.ids" > "$Q/$1.log" 2>&1
  log "$1 rc=$?: $(grep -E '^qwen4-spec' "$Q/$1.log" | tail -1 | cut -c1-150)"; g "$1"
  rm -f "$Q/$1.nsys-rep"
done
g after
python3 -IB - "$Q" > "$Q/attr.txt" 2>&1 <<'PY'
import sqlite3, os, sys
q = sys.argv[1]
for t in ("P", "S"):
    p = os.path.join(q, t + ".sqlite")
    if not os.path.exists(p): print(t, "MISSING"); continue
    c = sqlite3.connect(p)
    rows = c.execute("""select s.value, k.gridX, k.gridY, k.blockX, count(*), avg(k.end-k.start), sum(k.end-k.start)
        from CUPTI_ACTIVITY_KIND_KERNEL k join StringIds s on k.shortName = s.id
        group by s.value, k.gridX, k.gridY, k.blockX order by sum(k.end-k.start) desc limit 45""").fetchall()
    tot = c.execute("select sum(end-start) from CUPTI_ACTIVITY_KIND_KERNEL").fetchone()[0]
    print("==", t, "kernel total ms %.1f" % (tot / 1e6))
    for sid, cnt, s in c.execute("select streamId, count(*), sum(end-start) from CUPTI_ACTIVITY_KIND_KERNEL group by streamId order by 3 desc"):
        print("  stream %-4d kernels %7d total %8.1f ms" % (sid, cnt, s / 1e6))
    ra = c.execute("select min(start), max(end) from CUPTI_ACTIVITY_KIND_KERNEL").fetchone()
    print("  span ms %.1f" % ((ra[1] - ra[0]) / 1e6))
    for n, gx, gy, bx, cnt, avg, s in rows:
        print("  %-28s grid %6d x %-4d block %4d  N~%-7d calls %6d avg %7.1f us total %7.1f ms" % (n[:34], gx, gy, bx, gx * (bx // 32), cnt, avg / 1e3, s / 1e6))
PY
log "ATTR_DONE"
