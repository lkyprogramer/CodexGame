#!/usr/bin/env bash
# Q4-21 P-H (v3.0.377): a harder task panel for the deployed Swift attention overlay (F3 [待验证] after SWD2). Same binary F
# (fork 16, astral-q4-f579a4f8, already built), no build. Arms: A = the deployment without the overlay (v3.0.372),
# W = the deployment (v3.0.376, A + ASTRAL_Q4_OVERLAY). One server per arm, A then W; each runs q4_task_panel_h.py (36 items:
# hmath-14, hcode-10, lret-6 at 120,000 / 190,000 tokens, instr-6; greedy once + think seeds 1-8, max_tokens 16384).
# Decided before the run:
#   PH1 324 records per arm, no request errors, the same items sha256; W's load line names "overlay 130", A's no overlay;
#   PH2 think pooled (288): W >= A - 14, and the one-sided exact sign test over discordant (item, seed) pairs does not show W
#       worse at p < 0.05;
#   PH3 lret: think W >= A - 4 (of 48), greedy W >= A - 1 (of 6);
#   PH4 greedy pooled: W >= A - 3 (of 36).
#   PH1-PH4 pass: the overlay stays deployed (SWIFT KEEP). Any of PH2-PH4 fails: the deployment drops the overlay (SWIFT ROLLBACK).
# usage (from $LAB): (setsid bash scratch/q4_ph_gate.sh <package commit> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/ph_gate"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}
F="$LAB/runs/q4/bin/astral-q4-f579a4f8"
CORPUS="$LAB/runs/t17/inputs/corpus.txt"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
[ -x "$F" ] || { log "missing binary"; exit 1; }
bash scratch/safe_io.sh || { log "timing phase: not running"; exit 1; }
python3 -IB scratch/q4_task_panel_h.py --self-check > "$Q/self_check.json" || { log "self-check failed"; exit 1; }
log "package $PC; F $(sha256sum "$F" | cut -c1-16); self-check $(cut -c1-120 "$Q/self_check.json")"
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
  local e="$H18 $SD ASTRAL_Q4_REUSE=1 ASTRAL_Q4_REUSE_CK=8192 ASTRAL_Q4_TOK_CACHE=1 ASTRAL_Q4_DFEED_TAIL=1 ASTRAL_Q4_TOK_PAR=1 ASTRAL_Q4_REUSE_TAIL=2 ASTRAL_Q4_GPU_SAMPLE=1 ASTRAL_Q4_SPEC_SAMPLE=1 ASTRAL_Q4_PLE_WARM=1"
  case $1 in A) echo "$e" ;; W) echo "$e ASTRAL_Q4_OVERLAY=$OV" ;; esac
}
arm() {
  local a=$1 SP up used
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$a: GPU busy ($used MiB used)"; return; }
  env $(armenv $a) ASTRAL_REQUEST_LOG="$Q/reqlog_$a.jsonl" "$F" serve-qwen4 "$M" --draft "$D" --ctx 206848 --tmax 4096 --port 8794 > "$Q/serve_$a.log" 2>&1 &
  SP=$!
  up=1; for _ in $(seq 1 600); do curl -sf localhost:8794/health > /dev/null && { up=0; break; }; kill -0 $SP 2>/dev/null || break; sleep 1; done
  if [ $up = 0 ]; then
    log "$a up: $(grep -E 'loaded' "$Q/serve_$a.log" | cut -c1-220)"
    timeout 25200 python3 -IB scratch/q4_task_panel_h.py http://localhost:8794 "$CORPUS" $a "$Q/ph_$a.jsonl" --seeds 8 --max-tokens 16384 > "$Q/panel_$a.out" 2>&1
    log "$a panel rc=$?: $(tail -1 "$Q/panel_$a.out" | cut -c1-200)"
  else log "$a: server did not come up: $(tail -2 "$Q/serve_$a.log" | tr '\n' ' ')"; fi
  kill $SP 2>/dev/null; wait $SP 2>/dev/null
  g "$a"
}
g before
used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB used)"; exit 1; }
arm A; arm W
g after
python3 -IB - "$Q" > "$Q/verdict.txt" 2>&1 <<'PY'
import json, math, os, sys
q = sys.argv[1]
def lines(p):
    try: return [json.loads(l) for l in open(p) if l.strip()]
    except (OSError, ValueError): return []
def text(p):
    try: return open(p).read()
    except OSError: return ""
ld = {a: [l for l in text(os.path.join(q, "serve_%s.log" % a)).splitlines() if "loaded" in l] for a in "AW"}
ov_ok = bool(ld["W"]) and "overlay 130" in ld["W"][0] and bool(ld["A"]) and "overlay" not in ld["A"][0]
P = {a: {(x["track"], x["seed"], x["item"]): x for x in lines(os.path.join(q, "ph_%s.jsonl" % a))} for a in "AW"}
err = [(a,) + k for a in P for k, x in P[a].items() if (x["why"] or "").startswith("error")]
shas = {x["items_sha256"] for a in P for x in P[a].values()}
ok1 = ov_ok and all(len(P[a]) == 36 * 9 for a in P) and not err and len(shas) == 1
print("PH1", "PASS" if ok1 else "FAIL", "records A %d W %d; errors %s; items sha %s; load lines A %r W %r" % (len(P["A"]), len(P["W"]), err[:6], sorted(shas), (ld["A"] or [""])[0][-60:], (ld["W"] or [""])[0][-60:]))
keys = sorted(set(P["A"]) | set(P["W"]), key=repr)
def ok(a, k): return P[a].get(k, {}).get("pass", False)
def n(a, tr, suite=None): return sum(ok(a, k) for k in keys if k[0] == tr and (suite is None or (P["A"].get(k) or P["W"].get(k))["suite"] == suite))
ta, tw, ga, gw = n("A", "think"), n("W", "think"), n("A", "greedy"), n("W", "greedy")
aw = sum(1 for k in keys if k[0] == "think" and ok("A", k) and not ok("W", k))
wa = sum(1 for k in keys if k[0] == "think" and ok("W", k) and not ok("A", k))
m = aw + wa
p = sum(math.comb(m, i) for i in range(aw, m + 1)) / 2 ** m if m else 1.0
ok2 = tw >= ta - 14 and p >= 0.05
print("PH2", "PASS" if ok2 else "FAIL", "think W %d vs A %d of 288; discordant A-only %d, W-only %d, one-sided p(W worse) %.4f" % (tw, ta, aw, wa, p))
lta, ltw, lga, lgw = n("A", "think", "lret-6"), n("W", "think", "lret-6"), n("A", "greedy", "lret-6"), n("W", "greedy", "lret-6")
ok3 = ltw >= lta - 4 and lgw >= lga - 1
print("PH3", "PASS" if ok3 else "FAIL", "lret think W %d vs A %d of 48; greedy W %d vs A %d of 6" % (ltw, lta, lgw, lga))
ok4 = gw >= ga - 3
print("PH4", "PASS" if ok4 else "FAIL", "greedy W %d vs A %d of 36" % (gw, ga))
for tr in ("greedy", "think"):
    for s in ("hmath-14", "hcode-10", "lret-6", "instr-6"):
        print("  %s %s: W %d, A %d" % (tr, s, n("W", tr, s), n("A", tr, s)))
for a in "AW":
    xs = [x for x in P[a].values() if x["track"] == "think"]
    trunc = sum(1 for x in P[a].values() if x["finish"] == "length")
    toks = sum((x.get("usage") or {}).get("completion_tokens", 0) for x in xs)
    wall = sum(x.get("total_ms") or 0 for x in P[a].values()) / 1e3
    print("  %s: truncated %d; think completion tokens %d; panel wall %.0f s" % (a, trunc, toks, wall))
fails = {}
for k in keys:
    for a in "AW":
        if not ok(a, k):
            fails.setdefault(a, {}).setdefault(k[2], []).append(k[1] if k[1] is not None else "g")
for a in "AW":
    print("  %s failures by item: %s" % (a, {i: v for i, v in sorted(fails.get(a, {}).items())}))
print("SWIFT", "KEEP" if ok1 and ok2 and ok3 and ok4 else ("ROLLBACK" if ok1 else "INCOMPLETE"))
PY
log "verdict: $(grep -E '^(PH|SWIFT)' "$Q/verdict.txt" | tr '\n' '|' | cut -c1-1200)"
log "PH_DONE"
