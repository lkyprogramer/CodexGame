#!/usr/bin/env bash
# Q4-21 nsys11 (exploration only, no verdict): nsys10 split by launch shape (grid, block), doc_32768 and 204,800: where plain decode time goes on the P12 deployment arm h18b (h17b + BF16_MW=1): nsys
# --cuda-graph-trace=node on doc_32768 and doc_204800 with --n 128; kernels of the decode window (the last "steps in M ms" of the log,
# from the end of the trace) summed per name, per step, with the idle time between them. Binary F = astral-q4-9fac6103.
# usage (from $LAB): (setsid bash scratch/q4_nsys11.sh <package commit> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/nsys11"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; F="$LAB/runs/q4/bin/astral-q4-9fac6103"; QG="$LAB/runs/queue_20261207g"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
log "package $PC; F $(sha256sum "$F" | cut -c1-16)"
export CUDA_MODULE_LOADING=EAGER
for v in $(compgen -v ASTRAL_); do unset "$v"; done
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
HK="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_EXPERTS_GGUF=$IQ ASTRAL_Q4_DENSE_MMA=f16 ASTRAL_Q8_WARP_ROWS=4 ASTRAL_Q4_AHEAD=16 ASTRAL_Q4_AHEAD_V=0 ASTRAL_Q4_FAST_SMALL=1 ASTRAL_Q4_AHEAD_UP=1 ASTRAL_Q4_GRAPH=2"
H8="$HK ASTRAL_Q4_ATTN_MMA=1 ASTRAL_Q4_HC_MMA=1 ASTRAL_Q4_P1_ROUTER=1 ASTRAL_Q4_IDX_MMA=1 ASTRAL_GDN_R8=1 ASTRAL_Q4_GEMM_L=1 ASTRAL_Q4_MOE_NOREP=1 ASTRAL_Q4_HC_FUSE=1"
H11="$H8 ASTRAL_Q4_BF16_L=1 ASTRAL_Q4_HC_IRMS=1 ASTRAL_Q4_PF_OVERLAP=1 ASTRAL_Q4_DENSE_S8=1 ASTRAL_Q4_IQ_S8=1 ASTRAL_Q4_TOPK2=1 ASTRAL_Q4_IQ_T128=1 ASTRAL_Q4_BF16_M=1 ASTRAL_Q4_ATTN_NS=4 ASTRAL_Q4_SWQ8=1"
H13="$H11 ASTRAL_Q4_SCRATCH_ALIAS=1 ASTRAL_Q4_TMAX=4096 ASTRAL_Q4_IQ_RAW=1 ASTRAL_Q4_S8_SC=1 ASTRAL_GDN_R8V=1 ASTRAL_Q4_ATTN_KV1=1 ASTRAL_Q4_HC_MIX2=1 ASTRAL_Q4_HC_LAZY=1 ASTRAL_Q4_IQ_W8=1 ASTRAL_Q4_PREQ=1 ASTRAL_Q4_IQ_SWQ=1 ASTRAL_Q4_COMB_INJ=1 ASTRAL_Q4_QX_SHARE=1 ASTRAL_Q4_MIX_Q=1 ASTRAL_Q4_S8_LW=1 ASTRAL_Q4_IDX_G=1 ASTRAL_Q4_TOPK3=1 ASTRAL_Q4_IQ_LB=1 ASTRAL_Q4_ATTN_VT=3 ASTRAL_GDN_R8U=4 ASTRAL_Q4_BF16_MW=1"
run() {  # doc length
  local d=$1 used c
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$d rc=98: GPU busy ($used MiB used)"; return; }
  env $H13 timeout 3600 nsys profile --trace=cuda --cuda-graph-trace=node --sample=none --cpuctxsw=none --force-overwrite true -o "$Q/P_$d" "$F" qwen4-spec "$M" none "$Q/P_$d" --n 128 --capacity 206848 --tmax 4096 @"$QG/doc_$d.ids" > "$Q/P_$d.log" 2>&1; c=$?
  log "$d rc=$c: $(grep -E '^qwen4-spec|rror' "$Q/P_$d.log" | tail -1 | cut -c1-200)"
  g "P_$d"
  nice -n 19 nsys export --type sqlite --force-overwrite true -o "$Q/P_$d.sqlite" "$Q/P_$d.nsys-rep" > "$Q/export_$d.log" 2>&1; log "export $d rc=$?"
  rm -f "$Q/P_$d.nsys-rep"
  python3 -IB - "$Q/P_$d.sqlite" "$Q/P_$d.log" > "$Q/dec_$d.txt" 2>&1 <<'PY'
import re, sqlite3, sys
db, logf = sys.argv[1], sys.argv[2]
m = re.findall(r"(\d+) steps in (\d+) ms", open(logf).read())
steps, ms = int(m[-1][0]), int(m[-1][1])
c = sqlite3.connect(db)
k = c.execute("select k.start, k.end, s.value || ' g' || k.gridX || 'x' || k.gridY || 'x' || k.gridZ || ' b' || k.blockX || ' sm' || k.dynamicSharedMemory, k.streamId from CUPTI_ACTIVITY_KIND_KERNEL k join StringIds s on s.id = k.shortName order by k.start").fetchall()
k = [(s, e, n) for s, e, n, _ in k]
end = max(e for _, e, _ in k)
lo = end - ms * 1e6
w = [x for x in k if x[0] >= lo]
busy = sum(e - s for s, e, _ in w)
span = (w[-1][1] - w[0][0]) if w else 0
print("steps %d, %d ms in the log; window %d kernels, span %.2f ms, kernel time %.2f ms (%.3f ms per step), idle %.2f ms (%.3f ms per step), %.0f kernels per step" % (
    steps, ms, len(w), span / 1e6, busy / 1e6, busy / 1e6 / steps, (span - busy) / 1e6, (span - busy) / 1e6 / steps, len(w) / steps))
agg = {}
for s, e, n in w:
    a = agg.setdefault(n, [0, 0]); a[0] += e - s; a[1] += 1
for n, (t, cnt) in sorted(agg.items(), key=lambda x: -x[1][0])[:45]:
    print("  %-80s %7.3f ms/step %5.1f%% %6.1f calls/step %7.2f us each" % (n[:80], t / 1e6 / steps, 100 * t / busy, cnt / steps, t / 1e3 / cnt))
PY
  log "dec $d rc=$?: $(head -1 "$Q/dec_$d.txt" | cut -c1-220)"
  rm -f "$Q/P_$d.sqlite"
}
g before
run 32768
run 204800
g after
log "NSYS11_DONE"
