#!/usr/bin/env bash
# Q4-22 D2b spec-round gaps (v3.0.408, exploration only, no verdict): D2 again with --cuda-graph-trace=graph (D2 used node, which slows every
# cuGraphLaunch: a3 12.57 ms/round under nsys vs 9.95 in the CLI), so the gaps are the real ones; graph runs come from CUPTI_ACTIVITY_KIND_GRAPH_TRACE.
# Deployment kernel env
# (H18 + SD + PF_NL0 + Swift overlay + GDN_R8U=5 + HC_MIX64), binary astral-q4-805bf505, no build.
#   nsys --trace=cuda --cuda-graph-trace=graph of qwen4-spec on a3, doc_32768 and doc_204800 (--n 256); in the spec decode window: kernel, memcpy (by kind,
#   with bytes) and memset time per round, true idle, gap sizes, the kernels that follow the largest gaps, and the CUDA API time.
# usage (from $LAB): (setsid bash scratch/q4_d2b_gaps.sh <package commit> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/d2b_gaps"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; F="$LAB/runs/q4/bin/astral-q4-805bf505"; QG="$LAB/runs/queue_20261207g"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
OV="$MODELS/qwen4/swift-attn-overlay@b4be5d4"
cd "$LAB" || exit 1
[ -x "$F" ] && [ -d "$OV" ] || { log "missing binary or overlay"; exit 1; }
log "package $PC; F $(sha256sum "$F" | cut -c1-16)"
export CUDA_MODULE_LOADING=EAGER
for v in $(compgen -v ASTRAL_); do unset "$v"; done
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
HK="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_EXPERTS_GGUF=$IQ ASTRAL_Q4_DENSE_MMA=f16 ASTRAL_Q8_WARP_ROWS=4 ASTRAL_Q4_AHEAD=16 ASTRAL_Q4_AHEAD_V=0 ASTRAL_Q4_FAST_SMALL=1 ASTRAL_Q4_AHEAD_UP=1 ASTRAL_Q4_GRAPH=2"
H8="$HK ASTRAL_Q4_TMAX=2048 ASTRAL_Q4_ATTN_MMA=1 ASTRAL_Q4_HC_MMA=1 ASTRAL_Q4_P1_ROUTER=1 ASTRAL_Q4_IDX_MMA=1 ASTRAL_GDN_R8=1 ASTRAL_Q4_GEMM_L=1 ASTRAL_Q4_MOE_NOREP=1 ASTRAL_Q4_HC_FUSE=1"
H9="$H8 ASTRAL_Q4_BF16_L=1 ASTRAL_Q4_HC_IRMS=1 ASTRAL_Q4_PF_OVERLAP=1"
H10="$H9 ASTRAL_Q4_DENSE_S8=1 ASTRAL_Q4_IQ_S8=1 ASTRAL_Q4_TOPK2=1 ASTRAL_Q4_IQ_T128=1"
H11="$H10 ASTRAL_Q4_BF16_M=1 ASTRAL_Q4_ATTN_NS=4 ASTRAL_Q4_SWQ8=1"
H12="$H11 ASTRAL_Q4_SCRATCH_ALIAS=1 ASTRAL_Q4_TMAX=4096"
H13="$H12 ASTRAL_Q4_IQ_RAW=1 ASTRAL_Q4_S8_SC=1 ASTRAL_GDN_R8V=1 ASTRAL_Q4_ATTN_KV1=1 ASTRAL_Q4_HC_MIX2=1 ASTRAL_Q4_HC_LAZY=1 ASTRAL_Q4_IQ_W8=1 ASTRAL_Q4_PREQ=1 ASTRAL_Q4_IQ_SWQ=1"
H14="$H13 ASTRAL_Q4_COMB_INJ=1 ASTRAL_Q4_QX_SHARE=1 ASTRAL_Q4_MIX_Q=1 ASTRAL_Q4_S8_LW=1 ASTRAL_Q4_IDX_G=1 ASTRAL_Q4_TOPK3=1"
H15="$H14 ASTRAL_Q4_IQ_LB=1"
H16="$H15 ASTRAL_Q4_ATTN_VT=3"
H17="$H16 ASTRAL_GDN_R8U=4"; H18="$H17 ASTRAL_Q4_BF16_MW=1"
E="$H18 ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_DRAFT_FLOOR=0.35 ASTRAL_Q4_PF_NL0=1 ASTRAL_Q4_OVERLAY=$OV ASTRAL_GDN_R8U=5 ASTRAL_Q4_HC_MIX64=1"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$D"/*.safetensors "$IQ" "$OV"/* > /dev/null 2>&1; log "page cache: read in $(( $(date +%s) - t0 )) s"
busy() { local used; used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -ge 1024 ] && { log "$1 rc=98: GPU busy ($used MiB used)"; return 0; }; return 1; }
g before
an() {  # prompt
  local p=$1 s="N_$1"; busy "$s" && return
  env $E timeout 3600 nsys profile --trace=cuda --cuda-graph-trace=graph --sample=none --cpuctxsw=none --force-overwrite true -o "$Q/$s" "$F" qwen4-spec "$M" "$D" "$Q/$s" --n 256 --capacity 206848 --tmax 4096 @"$QG/$p.ids" > "$Q/$s.log" 2>&1
  log "$s rc=$?: $(grep -E '^qwen4-spec|rror' "$Q/$s.log" | tail -1 | cut -c1-200)"; g "$s"
  nice -n 19 nsys export --type sqlite --force-overwrite true -o "$Q/$s.sqlite" "$Q/$s.nsys-rep" > "$Q/export_$p.log" 2>&1; log "export $p rc=$?"
  rm -f "$Q/$s.nsys-rep"
  python3 -IB - "$Q/$s.sqlite" "$Q/$s.json" > "$Q/gaps_$p.txt" 2>&1 <<'PY'
import json, sqlite3, sys
db, js = sys.argv[1], sys.argv[2]
run = json.load(open(js))["spec"]
n, ms = len(run["rounds"]), run["decode_ms"]
c = sqlite3.connect(db)
names = {i: v for i, v in c.execute("select id, value from StringIds")}
ks = c.execute("select start, end, shortName from CUPTI_ACTIVITY_KIND_KERNEL").fetchall()
try: ks += [(s, e, -1) for s, e in c.execute("select start, end from CUPTI_ACTIVITY_KIND_GRAPH_TRACE")]
except sqlite3.Error as x: print("no graph trace table:", x)
names[-1] = "GRAPH"
end = max(e for _, e, _ in ks); lo = end - ms * 1e6
ev = [(s, e, "K", names.get(nm, "?")) for s, e, nm in ks if s >= lo]
kind = {1: "H2D", 2: "D2H", 8: "D2D", 10: "P2P"}
mb = {}
for s, e, k, b in c.execute("select start, end, copyKind, bytes from CUPTI_ACTIVITY_KIND_MEMCPY where start >= ?", (lo,)):
    t = kind.get(k, "cp%d" % k); ev.append((s, e, t, t)); a = mb.setdefault(t, [0, 0, 0]); a[0] += 1; a[1] += b; a[2] += e - s
for s, e in c.execute("select start, end from CUPTI_ACTIVITY_KIND_MEMSET where start >= ?", (lo,)):
    ev.append((s, e, "SET", "memset")); a = mb.setdefault("SET", [0, 0, 0]); a[0] += 1; a[2] += e - s
ev.sort()
busy, gaps, cs, ce, last = 0, [], ev[0][0], ev[0][1], ev[0][3]
for s, e, t, nm in ev[1:]:
    if s > ce:
        busy += ce - cs; gaps.append((s - ce, last, nm)); cs, ce = s, e
    else: ce = max(ce, e)
    last = nm
busy += ce - cs
span = ce - ev[0][0]
kt = sum(e - s for s, e, t, _ in ev if t == "K")
print("rounds %d, decode %.0f ms (%.3f ms/round); span %.3f ms/round; device busy %.3f ms/round; idle %.3f ms/round (%.1f%%); kernel time %.3f ms/round" % (
    n, ms, ms / n, span / 1e6 / n, busy / 1e6 / n, (span - busy) / 1e6 / n, 100 * (span - busy) / span, kt / 1e6 / n))
for t, (cnt, b, d) in sorted(mb.items()):
    print("  %-4s %6.1f per round, %8.3f MB/round, device %.3f ms/round" % (t, cnt / n, b / 1e6 / n, d / 1e6 / n))
for a, b in ((0, 5), (5, 20), (20, 100), (100, 500), (500, 1e9)):
    sel = [g for g, _, _ in gaps if a * 1e3 <= g < b * 1e3]
    print("  gaps %g-%g us: %.1f per round, %.3f ms/round" % (a, b, len(sel) / n, sum(sel) / 1e6 / n))
agg = {}
for g, p, nx in gaps:
    if g < 20e3: continue
    k = (p[:40], nx[:40]); a = agg.setdefault(k, [0, 0]); a[0] += 1; a[1] += g
print("gaps >= 20 us by (before -> after):")
for (p, nx), (cnt, t) in sorted(agg.items(), key=lambda x: -x[1][1])[:20]:
    print("  %-40s -> %-40s %5.2f per round %7.3f ms/round %6.1f us avg" % (p, nx, cnt / n, t / 1e6 / n, t / 1e3 / cnt))
api = {}
for nid, s, e in c.execute("select nameId, start, end from CUPTI_ACTIVITY_KIND_RUNTIME where start >= ?", (lo,)):
    a = api.setdefault(names.get(nid, str(nid)), [0, 0]); a[0] += 1; a[1] += e - s
print("CUDA API (host) in the window:")
for nm, (cnt, t) in sorted(api.items(), key=lambda x: -x[1][1])[:14]:
    print("  %-40s %6.1f per round %7.3f ms/round" % (nm[:40], cnt / n, t / 1e6 / n))
PY
  log "gaps $p rc=$?: $(head -1 "$Q/gaps_$p.txt" | cut -c1-230)"
  rm -f "$Q/$s.sqlite"
}
an a3
an doc_204800
g after
log "D2_DONE"
