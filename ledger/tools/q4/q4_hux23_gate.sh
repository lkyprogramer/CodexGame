#!/usr/bin/env bash
# Q4-21 HX23 (v3.0.385): ASTRAL_Q4_DRAFT_FLOOR for the sampled path (the open "tau >= 0.4" sweep of v3.0.265; 0.35 was chosen
# on greedy drafts). Think requests with the recommended sampling run spec-sampled with about 2.7-3.0 accepted per round
# against 3.8-3.9 for greedy, so a higher floor (shorter drafts) may pay. Spec sampling verifies exactly, so the floor changes
# speed, not the output distribution. Same binary as the deployment (fork 19, astral-q4-7b2e025a), no build:
#   A  the deployment (v3.0.383, floor 0.35)    B  floor 0.5    C  floor 0.65
# Rounds A1 B1 C1 C2 B2 A2: q4_http_ux2.py think 32768 and 204800 (--grow 4, --answer-tokens 4096) and greedy 32768 (--grow 4).
# Decode speed from the request log: per arm and mode (spec-sampled, spec), sum decode_ms / sum generated tokens per round.
# Decided before the run:
#   HF1 every request 200 with its checks passed, the same number of records per round;
#   HF2 for a candidate X (B or C): spec-sampled ms per token (median of its rounds) X <= 0.97 x A, and spec (greedy) X <= 1.01 x A;
#   HF3 first valid output (median of the rounds) X <= 1.02 x A + 10 ms for cold / tool / followup / grow_rewrite / rewrite;
#   The candidate passing HF1-HF3 with the lower spec-sampled ms per token deploys; none: the floor stays 0.35.
# usage (from $LAB): (setsid bash scratch/q4_hux23_gate.sh <package commit> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/hux23_gate"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}
F="$LAB/runs/q4/bin/astral-q4-7b2e025a"
CORPUS="$LAB/runs/t17/inputs/corpus.txt"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
[ -x "$F" ] || { log "missing binary"; exit 1; }
bash scratch/safe_io.sh || { log "timing phase: not running"; exit 1; }
log "package $PC; F $(sha256sum "$F" | cut -c1-16)"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" "$D"/*.safetensors > /dev/null; log "page cache: read in $(( $(date +%s) - t0 )) s"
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
SD="ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_DRAFT_FLOOR=0.35"
OV="$MODELS/qwen4/swift-attn-overlay@b4be5d4"
[ -s "$OV/MANIFEST.json" ] || { log "no overlay"; exit 1; }
armenv() {
  local e="$H18 ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_REUSE=1 ASTRAL_Q4_REUSE_CK=8192 ASTRAL_Q4_TOK_CACHE=1 ASTRAL_Q4_DFEED_TAIL=1 ASTRAL_Q4_TOK_PAR=1 ASTRAL_Q4_REUSE_TAIL=2 ASTRAL_Q4_GPU_SAMPLE=1 ASTRAL_Q4_SPEC_SAMPLE=1 ASTRAL_Q4_PLE_WARM=1 ASTRAL_Q4_TOK_PAR_MIN=16384 ASTRAL_Q4_TOK_PREFIX=1 ASTRAL_Q4_REUSE_END=256 ASTRAL_Q4_OVERLAY=$OV"
  case $1 in A) echo "$e ASTRAL_Q4_DRAFT_FLOOR=0.35" ;; B) echo "$e ASTRAL_Q4_DRAFT_FLOOR=0.5" ;; C) echo "$e ASTRAL_Q4_DRAFT_FLOOR=0.65" ;; esac
}
arm() {  # arm, round
  local a=$1 r=$2 SP up used
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$a $r: GPU busy ($used MiB used)"; return; }
  env $(armenv $a) ASTRAL_REQUEST_LOG="$Q/reqlog_${a}_$r.jsonl" "$F" serve-qwen4 "$M" --draft "$D" --ctx 206848 --tmax 4096 --port 8794 > "$Q/serve_${a}_$r.log" 2>&1 &
  SP=$!
  up=1; for _ in $(seq 1 600); do curl -sf localhost:8794/health > /dev/null && { up=0; break; }; kill -0 $SP 2>/dev/null || break; sleep 1; done
  if [ $up = 0 ]; then
    log "$a r$r up: $(grep -E 'loaded' "$Q/serve_${a}_$r.log" | cut -c1-220)"
    for n in 32768 204800; do
      timeout 3600 python3 -IB scratch/q4_http_ux2.py http://localhost:8794 "$CORPUS" $n "hx23-t-r$r-$n" "$Q/ux_${a}_$r.jsonl" --think --grow 4 --answer-tokens 4096 >> "$Q/ux.err" 2>&1
      log "$a r$r think $n rc=$?"
    done
    timeout 1800 python3 -IB scratch/q4_http_ux2.py http://localhost:8794 "$CORPUS" 32768 "hx23-g-r$r" "$Q/ux_${a}_$r.jsonl" --grow 4 >> "$Q/ux.err" 2>&1
    log "$a r$r greedy 32768 rc=$?"
  else log "$a r$r: server did not come up: $(tail -2 "$Q/serve_${a}_$r.log" | tr '\n' ' ')"; fi
  kill $SP 2>/dev/null; wait $SP 2>/dev/null
  g "${a}_$r"
}
g before
used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB used)"; exit 1; }
arm A 1; arm B 1; arm C 1; arm C 2; arm B 2; arm A 2
g after
python3 -IB - "$Q" > "$Q/verdict.txt" 2>&1 <<'PY'
import json, os, statistics, sys
q = sys.argv[1]
RS, ARMS = (1, 2), "ABC"
def lines(p):
    try: return [json.loads(l) for l in open(p) if l.strip()]
    except (OSError, ValueError): return []
U = {(a, r): lines(os.path.join(q, "ux_%s_%d.jsonl" % (a, r))) for a in ARMS for r in RS}
bad = [(k, x["tag"], x["req"]) for k, v in U.items() for x in v if not (x["status"] == 200 and (x["check"] or {}).get("pass"))]
n_ux = {k: len(v) for k, v in U.items()}
ok1 = not bad and len(set(n_ux.values())) == 1 and min(n_ux.values()) > 0
print("HF1", "PASS" if ok1 else "FAIL", "records %s; failed %s" % (n_ux, bad[:6]))
spd = {}
for a in ARMS:
    for r in RS:
        acc = {}
        for x in lines(os.path.join(q, "reqlog_%s_%d.jsonl" % (a, r))):
            if x.get("event") != "request_end": continue
            d = x["data"]
            m = d.get("mode")
            if m not in ("spec-sampled", "spec") or not d.get("tokens"): continue
            e = acc.setdefault(m, [0.0, 0, 0, 0])
            e[0] += d.get("decode_ms") or 0; e[1] += len(d["tokens"]); e[2] += d.get("accepted") or 0; e[3] += d.get("rounds") or 0
        for m, e in acc.items():
            spd.setdefault((a, m), []).append((e[0] / e[1] if e[1] else None, e[2] / e[3] if e[3] else None, e[1]))
for k in sorted(spd):
    print("  %s %s: ms/token %s; accepted/round %s; tokens %s" % (k[0], k[1], [round(v[0], 3) for v in spd[k]], [round(v[1], 2) for v in spd[k]], [v[2] for v in spd[k]]))
def med(a, m):
    v = [x[0] for x in spd.get((a, m), []) if x[0]]
    return statistics.median(v) if v else None
fv = {}
for (a, r), v in U.items():
    for x in v:
        k = (x["panel"], x["tokens_target"], x["req"])
        if x["req"] in ("cold", "tool", "followup", "grow_rewrite", "rewrite") and x.get("first_valid_ms") is not None:
            fv.setdefault((a,) + k, []).append(x["first_valid_ms"])
best = None
for X in "BC":
    ss, sa, gs, ga = med(X, "spec-sampled"), med("A", "spec-sampled"), med(X, "spec"), med("A", "spec")
    ok2 = None not in (ss, sa, gs, ga) and ss <= 0.97 * sa and gs <= 1.01 * ga
    over = []
    for k in sorted({k[1:] for k in fv}):
        A_, X_ = fv.get(("A",) + k), fv.get((X,) + k)
        if not A_ or not X_: over.append("%s missing" % (k,)); continue
        if statistics.median(X_) > 1.02 * statistics.median(A_) + 10: over.append("%s %d %s %.0f vs %.0f" % (k[0], k[1], k[2], statistics.median(X_), statistics.median(A_)))
    print("HF2 %s" % X, "PASS" if ok2 else "FAIL", "spec-sampled ms/token %s vs A %s (%.3f); spec %s vs A %s" % (ss, sa, (ss / sa) if ss and sa else 0, gs, ga))
    print("HF3 %s" % X, "PASS" if not over else "FAIL", "over: %s" % (over or "none"))
    if ok1 and ok2 and not over and (best is None or ss < best[1]): best = (X, ss)
print("FLOOR", {"B": "0.5", "C": "0.65"}[best[0]] if best else "0.35 (unchanged)")
PY
log "verdict: $(grep -E '^(HF|FLOOR)' "$Q/verdict.txt" | tr '\n' '|' | cut -c1-1500)"
log "HX23_DONE"
