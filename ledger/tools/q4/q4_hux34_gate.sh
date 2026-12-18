#!/usr/bin/env bash
# L1 HX34 (v3.0.426): A-class deploy gate for ASTRAL_Q4_ROUTER_FUSE=2 + ASTRAL_Q4_AHEAD_V=16 + ASTRAL_Q4_AHEAD_VMAX=3 (fork aa15285).
#   ROUTER_FUSE=2: the MoE router GEMV, its top k (warp reductions) and the IQ_DQ quantize of up to 8 tokens in one launch (windows
#   10 and 12: the same bits, verify -0.4% to -1%). AHEAD_V=16 with AHEAD_VMAX: the L2 read-ahead of plain decode also for verify
#   launches of at most VMAX tokens (windows 14-15: reads only; 2-token verify 7-10% faster, wider launches keep no read-ahead).
#   Every output identical (CLI: spec == plain, the same tokens and rounds in every arm). Same binary F for both arms:
#   A  the production run.sh environment (v3.0.425: + PAR, IQ_DQ)      T  A + the three variables above
# Rounds A1 T1 T2 A2 A3 T3: q4_http_ux2.py think 32768 and 204800 (--grow 4, --answer-tokens 4096), greedy 32768 and 204800 (--grow 4).
# Decided before the run (HX30's rules; HT2's bounds from window 15 (spec vs B: 8K -3.7%, Chinese 8K -3.9%, 200K -1.3%; plus
# ROUTER_FUSE=2 about -0.5%): about half of the estimate at 32768; at 204800, whose estimate (~-2%) is within the panel's noise,
# only 'not slower'):
#   HT1 every ux2 request 200 with its checks passed, the same number of records per round;
#   HT2 greedy panels: decode ms per output token (total - first valid over completion tokens, requests with >= 64 of them, median
#       of the rounds per request) T / A geometric mean <= 0.995 at 204800 and <= 0.985 at 32768;
#   HT3 first valid output (median of the rounds) T <= 1.02 x A + 10 ms for cold / tool / followup / grow_rewrite / rewrite, and
#       greedy totals T <= 1.02 x A + 10 ms;
#   HT4 greedy panels: every request's content / reasoning / tool-call digests equal between the arms in every round.
#   T deploys on HT1-HT4. Think-panel digests are reported (the same bits: expected equal).
# usage (from $LAB): (setsid bash scratch/q4_hux34_gate.sh <package commit> <binary name> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/hux34_gate"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; F="$LAB/runs/q4/bin/${2:?binary}"
CORPUS="$LAB/runs/t17/inputs/corpus.txt"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
PROD=openclaw-qwen38-next.service
cd "$LAB" || exit 1
[ -x "$F" ] || { log "missing binary"; exit 1; }
cp "$LAB/scratch/vocab_freq64k.txt" "$Q/" || exit 1
log "package $PC; F $(sha256sum "$F" | cut -c1-16); vocab $(sha256sum "$Q/vocab_freq64k.txt" | cut -c1-16)"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" "$D"/*.safetensors > /dev/null; log "page cache: read in $(( $(date +%s) - t0 )) s"
export CUDA_MODULE_LOADING=EAGER
for v in $(compgen -v ASTRAL_); do unset "$v"; done
GUARD_BAD=0
finish() {
  if [ "$GUARD_BAD" = 0 ]; then sudo -n /usr/bin/systemctl start "$PROD"; log "prod start rc=$? ($(systemctl is-active "$PROD"))"
  else log "guard failed: production left stopped"; fi
}
g() { guard > "$Q/guard_$1.txt" 2>&1 || { GUARD_BAD=1; log "guard rc=3 at $1"; exit 3; }; }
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
  local e="$H18 $SD ASTRAL_Q4_REUSE=1 ASTRAL_Q4_REUSE_CK=8192 ASTRAL_Q4_TOK_CACHE=1 ASTRAL_Q4_DFEED_TAIL=1 ASTRAL_Q4_TOK_PAR=1 ASTRAL_Q4_REUSE_TAIL=2 ASTRAL_Q4_GPU_SAMPLE=1 ASTRAL_Q4_SPEC_SAMPLE=1 ASTRAL_Q4_PLE_WARM=1 ASTRAL_Q4_TOK_PAR_MIN=16384 ASTRAL_Q4_TOK_PREFIX=1 ASTRAL_Q4_REUSE_END=256 ASTRAL_Q4_PF_NL0=1 ASTRAL_Q4_REUSE_END_IN=1 ASTRAL_Q4_REUSE_END_IN_MIN=65536 ASTRAL_Q4_DFEED_LAST=1"
  e="$e ASTRAL_Q4_OVERLAY=$OV ASTRAL_GDN_R8U=5 ASTRAL_Q4_HC_MIX64=1 ASTRAL_Q4_PARK=3400 ASTRAL_CLAMP_MAX_TOKENS=1"
  e="$e ASTRAL_Q4_IQ_MRX=1 ASTRAL_Q4_TOPK_SEG=1 ASTRAL_Q4_DRAFT_ATTN2=1 ASTRAL_Q4_DRAFT_VOCAB=$Q/vocab_freq64k.txt ASTRAL_Q4_PAR=1 ASTRAL_Q4_IQ_DQ=1"
  case $1 in A) echo "$e" ;; T) echo "$e ASTRAL_Q4_ROUTER_FUSE=2 ASTRAL_Q4_AHEAD_V=16 ASTRAL_Q4_AHEAD_VMAX=3" ;; esac
}
arm() {  # arm, round
  local a=$1 r=$2 SP up used
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$a $r: GPU busy ($used MiB used)"; return; }
  env $(armenv $a) ASTRAL_REQUEST_LOG="$Q/reqlog_${a}_$r.jsonl" "$F" serve-qwen4 "$M" --draft "$D" --ctx 206848 --tmax 4096 --port 8794 > "$Q/serve_${a}_$r.log" 2>&1 &
  SP=$!
  up=1; for _ in $(seq 1 600); do curl -sf localhost:8794/health > /dev/null && { up=0; break; }; kill -0 $SP 2>/dev/null || break; sleep 1; done
  if [ $up = 0 ]; then
    log "$a r$r up: $(grep -E 'loaded|proposing' "$Q/serve_${a}_$r.log" | cut -c1-220 | tr '\n' ' ')"
    for n in 32768 204800; do
      timeout 3600 python3 -IB scratch/q4_http_ux2.py http://localhost:8794 "$CORPUS" $n "hx34-t-r$r-$n" "$Q/ux_${a}_$r.jsonl" --think --grow 4 --answer-tokens 4096 >> "$Q/ux.err" 2>&1
      log "$a r$r think $n rc=$?"
    done
    for n in 32768 204800; do
      timeout 1800 python3 -IB scratch/q4_http_ux2.py http://localhost:8794 "$CORPUS" $n "hx34-g-r$r-$n" "$Q/ux_${a}_$r.jsonl" --grow 4 >> "$Q/ux.err" 2>&1
      log "$a r$r greedy $n rc=$?"
    done
  else log "$a r$r: server did not come up: $(tail -2 "$Q/serve_${a}_$r.log" | tr '\n' ' ')"; fi
  kill $SP 2>/dev/null; wait $SP 2>/dev/null
  g "${a}_$r"
}
g before
trap finish EXIT
sudo -n /usr/bin/systemctl stop "$PROD"; log "prod stop rc=$?"
for i in $(seq 90); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB used)"; exit 1; }
arm A 1; arm T 1; arm T 2; arm A 2; arm A 3; arm T 3
g after
python3 -IB - "$Q" > "$Q/verdict.txt" 2>&1 <<'PY'
import json, os, statistics, sys
q = sys.argv[1]
RS = (1, 2, 3)
def lines(p):
    try: return [json.loads(l) for l in open(p) if l.strip()]
    except (OSError, ValueError): return []
U = {(a, r): lines(os.path.join(q, "ux_%s_%d.jsonl" % (a, r))) for a in "AT" for r in RS}
pm = {}
for a in "AT":
    for r in RS:
        for x in lines(os.path.join(q, "reqlog_%s_%d.jsonl" % (a, r))):
            if x.get("event") == "request_prompt":
                pm[(a, r, x["request_id"])] = x["data"]["prompt_ms"]
bad = [(k, x["tag"], x["req"]) for k, v in U.items() for x in v if not (x["status"] == 200 and (x["check"] or {}).get("pass"))]
n_ux = {k: len(v) for k, v in U.items()}
ok1 = not bad and len(set(n_ux.values())) == 1 and min(n_ux.values()) > 0
print("HT1", "PASS" if ok1 else "FAIL", "records %s; failed %s" % (n_ux, bad[:6]))
fv, tot = {}, {}
for (a, r), v in U.items():
    for x in v:
        k = (x["panel"], x["tokens_target"], x["req"])
        if x["req"] in ("cold", "tool", "followup", "grow_rewrite", "rewrite") and x.get("first_valid_ms") is not None:
            fv.setdefault((a,) + k, []).append(x["first_valid_ms"])
            tot.setdefault((a,) + k, []).append(x.get("total_ms") or 0)
over, rows = [], []
for k in sorted({k[1:] for k in fv}):
    A, T = fv.get(("A",) + k), fv.get(("T",) + k)
    if not A or not T:
        over.append("%s missing" % (k,)); continue
    a, t = statistics.median(A), statistics.median(T)
    rows.append("%s %d %s: first valid T %.0f vs A %.0f; total T %.0f vs A %.0f" % (k[0], k[1], k[2], t, a, statistics.median(tot[("T",) + k]), statistics.median(tot[("A",) + k])))
    if t > 1.02 * a + 10: over.append("%s %d %s %.0f vs %.0f" % (k[0], k[1], k[2], t, a))
    tt, ta_ = statistics.median(tot[("T",) + k]), statistics.median(tot[("A",) + k])
    if k[0] == "greedy" and tt > 1.02 * ta_ + 10: over.append("%s %d %s total %.0f vs %.0f" % (k[0], k[1], k[2], tt, ta_))
for l in rows: print("  " + l)
dm = {}
for (a, r), v in U.items():
    for x in v:
        ct = ((x.get("usage") or {}).get("completion_tokens") or 0)
        if x["panel"] == "greedy" and ct >= 64 and x.get("first_valid_ms") is not None and x.get("total_ms"):
            dm.setdefault((a, x["tokens_target"], x["req"]), []).append((x["total_ms"] - x["first_valid_ms"]) / ct)
ok2, ht2 = True, {}
for n in (32768, 204800):
    lr = []
    for req in sorted({k[2] for k in dm if k[1] == n}):
        A, T = dm.get(("A", n, req)), dm.get(("T", n, req))
        if A and T:
            lr.append(statistics.median(T) / statistics.median(A))
            print("  greedy %d %s: decode ms/token T %.3f vs A %.3f" % (n, req, statistics.median(T), statistics.median(A)))
    gm = (2.718281828459045 ** (sum(__import__("math").log(x) for x in lr) / len(lr))) if lr else None
    ht2[n] = gm
    ok2 = ok2 and gm is not None and gm <= (0.995 if n == 204800 else 0.985)
print("HT2", "PASS" if ok2 else "FAIL", "greedy decode T/A geometric mean: %s" % {n: (None if g is None else round(g, 4)) for n, g in ht2.items()})
print("HT3", "PASS" if not over else "FAIL", "over: %s" % (over or "none"))
G = {}
for (a, r), v in U.items():
    for x in v:
        if x["panel"] == "greedy":
            G.setdefault((a, r), []).append((x["req"], x.get("content_sha"), x.get("reasoning_sha"), x.get("tools_sha")))
diff = [(r, i) for r in RS for i, (u, t) in enumerate(zip(G.get(("A", r), []), G.get(("T", r), []))) if u != t]
ok4 = all(G.get(("A", r)) and len(G.get(("A", r), [])) == len(G.get(("T", r), [])) for r in RS) and not diff
print("HT4", "PASS" if ok4 else "FAIL", "greedy digests equal; records %s; differing %s" % ({k: len(v) for k, v in G.items()}, diff[:6]))
TH = {}
for (a, r), v in U.items():
    for x in v:
        if x["panel"] == "think":
            TH.setdefault((a, r), []).append((x["req"], x.get("content_sha"), x.get("reasoning_sha"), x.get("tools_sha")))
tdiff = [(r, i) for r in RS for i, (u, t) in enumerate(zip(TH.get(("A", r), []), TH.get(("T", r), []))) if u != t]
print("THINK_DIGESTS", "equal" if not tdiff else "differ %s" % tdiff[:8])
print("HX34", "DEPLOY" if ok1 and ok2 and not over and ok4 else "HOLD")
PY
log "verdict: $(grep -E '^(HT|REUSE)' "$Q/verdict.txt" | tr '\n' '|' | cut -c1-1500)"
log "HX34_DONE"
