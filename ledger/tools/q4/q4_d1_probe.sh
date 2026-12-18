#!/usr/bin/env bash
# Q4-22 D1 decode probe (v3.0.407, exploration only, no verdict): where the decode time goes on the v3.0.406 deployment kernel env
# (H18 + SD + PF_NL0 + Swift overlay + GDN_R8U=5 + HC_MIX64), binary astral-q4-805bf505, no build.
#   A: qwen4-spec with the DFlash2 draft on a1 a2 a3 l (chat prompts) and doc_32768 / doc_204800, --n 512, capacity 206,848, 2 rounds:
#      plain ms/step, spec ms/round split into draft / verify / commit, accepted tokens per round.
#   B: nsys --cuda-graph-trace=node of the same spec run on a3 and doc_204800 (--n 256): kernels in the decode window summed per name.
# usage (from $LAB): (setsid bash scratch/q4_d1_probe.sh <package commit> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/d1_probe"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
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
for r in 1 2; do for p in a1 a2 a3 l doc_32768 doc_204800; do
  s="S_${p}_$r"; busy "$s" && continue
  env $E timeout 3600 "$F" qwen4-spec "$M" "$D" "$Q/$s" --n 512 --capacity 206848 --tmax 4096 @"$QG/$p.ids" > "$Q/$s.log" 2>&1
  log "$s rc=$?: $(grep -E '^qwen4-spec|rror' "$Q/$s.log" | tail -1 | cut -c1-200)"; g "$s"
done; done
nsy() {  # prompt
  local p=$1 s="N_$1"; busy "$s" && return
  env $E timeout 3600 nsys profile --trace=cuda --cuda-graph-trace=node --sample=none --cpuctxsw=none --force-overwrite true -o "$Q/$s" "$F" qwen4-spec "$M" "$D" "$Q/$s" --n 256 --capacity 206848 --tmax 4096 @"$QG/$p.ids" > "$Q/$s.log" 2>&1
  log "$s rc=$?: $(grep -E '^qwen4-spec|rror' "$Q/$s.log" | tail -1 | cut -c1-200)"; g "$s"
  nice -n 19 nsys export --type sqlite --force-overwrite true -o "$Q/$s.sqlite" "$Q/$s.nsys-rep" > "$Q/export_$p.log" 2>&1; log "export $p rc=$?"
  rm -f "$Q/$s.nsys-rep"
  python3 -IB - "$Q/$s.sqlite" "$Q/$s.json" > "$Q/dec_$p.txt" 2>&1 <<'PY'
import json, sqlite3, sys
db, js = sys.argv[1], sys.argv[2]
run = json.load(open(js))["spec"]
rounds, ms = len(run["rounds"]), run["decode_ms"]
c = sqlite3.connect(db)
k = c.execute("select k.start, k.end, s.value || ' g' || k.gridX || 'x' || k.gridY || 'x' || k.gridZ || ' b' || k.blockX from CUPTI_ACTIVITY_KIND_KERNEL k join StringIds s on s.id = k.shortName order by k.start").fetchall()
end = max(e for _, e, _ in k)
w = [x for x in k if x[0] >= end - ms * 1e6]
busy = sum(e - s for s, e, _ in w)
span = (w[-1][1] - w[0][0]) if w else 0
print("spec rounds %d, decode %.0f ms; window %d kernels, span %.2f ms, kernel time %.3f ms/round, idle %.3f ms/round, %.0f kernels/round" % (
    rounds, ms, len(w), span / 1e6, busy / 1e6 / rounds, (span - busy) / 1e6 / rounds, len(w) / rounds))
agg = {}
for s, e, n in w:
    a = agg.setdefault(n, [0, 0]); a[0] += e - s; a[1] += 1
for n, (t, cnt) in sorted(agg.items(), key=lambda x: -x[1][0])[:50]:
    print("  %-78s %7.3f ms/round %5.1f%% %6.1f calls/round %7.2f us each" % (n[:78], t / 1e6 / rounds, 100 * t / busy, cnt / rounds, t / 1e3 / cnt))
PY
  log "dec $p rc=$?: $(head -1 "$Q/dec_$p.txt" | cut -c1-220)"
  rm -f "$Q/$s.sqlite"
}
nsy a3
nsy doc_204800
g after
python3 -IB - "$Q" > "$Q/sum.txt" 2>&1 <<'PY'
import json, os, statistics as st, sys
q = sys.argv[1]
print("%-11s %2s %9s %9s | %6s %6s %7s %7s %7s %7s | %8s %6s" % ("prompt", "r", "prefill", "plain/st", "rounds", "acc/r", "draft", "verify", "commit", "round", "spec/tok", "speedup"))
for r in (1, 2):
    for p in ("a1", "a2", "a3", "l", "doc_32768", "doc_204800"):
        try: o = json.load(open(os.path.join(q, "S_%s_%d.json" % (p, r))))
        except (OSError, ValueError): print(p, r, "MISSING"); continue
        pl = o["plain"]; sp = o["spec"]; R = sp["rounds"]; n = len(R)
        ps = pl["decode_ms"] / pl["steps"]
        d = sum(x["draft_ms"] for x in R) / n; v = sum(x["verify_ms"] for x in R) / n; c = sum(x["commit_ms"] for x in R) / n
        acc = sum(x["accepted"] for x in R) / n
        rt = sp["decode_ms"] / n; tok = sp["decode_ms"] / max(sp["produced"], 1)
        print("%-11s %2d %9.0f %9.3f | %6d %6.2f %7.3f %7.3f %7.3f %7.3f | %8.3f %6.2f %s" % (p, r, sp["prefill_ms"], ps, n, acc, d, v, c, rt, tok, ps / tok, "" if sp["equal_to_plain"] else "NOT_EQUAL"))
PY
log "D1_DONE"
