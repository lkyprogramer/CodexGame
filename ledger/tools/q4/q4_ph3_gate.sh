#!/usr/bin/env bash
# Q4-21 P-H3 (v3.0.392): audit F3 with a panel off the ceiling. P-G (28 items) found no signal between H-S and R0 but scored
# near full marks; P-H's harder items do not. A = the deployment without the Swift overlay (IQ3_S experts, original attention;
# binary fork 22, astral-q4-5b140dfe), R = R0 (M2a arm k: ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8, NVFP4 experts,
# --no-draft --ctx 40960, same binary). q4_task_panel_h.py --suite hmath-14,hcode-10,instr-6 (30 items; lret needs more than
# R0's context), greedy + think seeds 1-8 (270 requests per arm, max_tokens 16384). R0 does not fit the 200K deployment, so the
# result changes no deployment; it measures what the IQ3_S experts cost. Decided before the run:
#   PI1 270 records per arm, no request errors, the same items sha256;
#   PI2 think (240): IQ3_S_SIGNAL when A < R - 12 and the one-sided exact sign test over discordant (item, seed) pairs shows A
#       worse at p < 0.05; otherwise NO_SIGNAL. Greedy (30) and per-suite counts reported.
# usage (from $LAB): (setsid bash scratch/q4_ph3_gate.sh <package commit> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/ph3_gate"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}
F="$LAB/runs/q4/bin/astral-q4-5b140dfe"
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
  case $1 in
    A) echo "$H18 $SD ASTRAL_Q4_REUSE=1 ASTRAL_Q4_REUSE_CK=8192 ASTRAL_Q4_TOK_CACHE=1 ASTRAL_Q4_DFEED_TAIL=1 ASTRAL_Q4_TOK_PAR=1 ASTRAL_Q4_REUSE_TAIL=2 ASTRAL_Q4_GPU_SAMPLE=1 ASTRAL_Q4_SPEC_SAMPLE=1 ASTRAL_Q4_PLE_WARM=1 ASTRAL_Q4_TOK_PAR_MIN=16384 ASTRAL_Q4_TOK_PREFIX=1 ASTRAL_Q4_REUSE_END=256 ASTRAL_Q4_PF_NL0=1 ASTRAL_Q4_REUSE_END_IN=1 ASTRAL_Q4_REUSE_END_IN_MIN=65536" ;;
    R) echo "ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8" ;;
  esac
}
servargs() { case $1 in A) echo "--draft $D --ctx 206848" ;; R) echo "--no-draft --ctx 40960" ;; esac; }
arm() {
  local a=$1 SP up used
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$a: GPU busy ($used MiB used)"; return; }
  env $(armenv $a) ASTRAL_REQUEST_LOG="$Q/reqlog_$a.jsonl" "$F" serve-qwen4 "$M" $(servargs $a) --tmax 4096 --port 8794 > "$Q/serve_$a.log" 2>&1 &
  SP=$!
  up=1; for _ in $(seq 1 600); do curl -sf localhost:8794/health > /dev/null && { up=0; break; }; kill -0 $SP 2>/dev/null || break; sleep 1; done
  if [ $up = 0 ]; then
    log "$a up: $(grep -E 'loaded' "$Q/serve_$a.log" | cut -c1-220)"
    timeout 25200 python3 -IB scratch/q4_task_panel_h.py http://localhost:8794 "$CORPUS" $a "$Q/ph_$a.jsonl" --suite hmath-14,hcode-10,instr-6 --seeds 8 --max-tokens 16384 > "$Q/panel_$a.out" 2>&1
    log "$a panel rc=$?: $(tail -1 "$Q/panel_$a.out" | cut -c1-200)"
  else log "$a: server did not come up: $(tail -2 "$Q/serve_$a.log" | tr '\n' ' ')"; fi
  kill $SP 2>/dev/null; wait $SP 2>/dev/null
  g "$a"
}
g before
used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB used)"; exit 1; }
arm A; arm R
g after
python3 -IB - "$Q" > "$Q/verdict.txt" 2>&1 <<'PY'
import json, math, os, sys
q = sys.argv[1]
def lines(p):
    try: return [json.loads(l) for l in open(p) if l.strip()]
    except (OSError, ValueError): return []
P = {a: {(x["track"], x["seed"], x["item"]): x for x in lines(os.path.join(q, "ph_%s.jsonl" % a))} for a in "AR"}
err = [(a,) + k for a in P for k, x in P[a].items() if (x["why"] or "").startswith("error")]
shas = {x["items_sha256"] for a in P for x in P[a].values()}
ok1 = all(len(P[a]) == 270 for a in P) and not err and len(shas) == 1
print("PI1", "PASS" if ok1 else "FAIL", "records A %d R %d; errors %s; items sha %s" % (len(P["A"]), len(P["R"]), err[:6], sorted(shas)))
keys = sorted(set(P["A"]) | set(P["R"]), key=repr)
def ok(a, k): return P[a].get(k, {}).get("pass", False)
def n(a, tr, s=None): return sum(ok(a, k) for k in keys if k[0] == tr and (s is None or (P["A"].get(k) or P["R"].get(k))["suite"] == s))
ta, tr_ = n("A", "think"), n("R", "think")
ar = sum(1 for k in keys if k[0] == "think" and ok("R", k) and not ok("A", k))
ra = sum(1 for k in keys if k[0] == "think" and ok("A", k) and not ok("R", k))
m = ar + ra
p = sum(math.comb(m, i) for i in range(ar, m + 1)) / 2 ** m if m else 1.0
sig = ta < tr_ - 12 and p < 0.05
print("PI2", "IQ3_S_SIGNAL" if sig else "NO_SIGNAL", "think A %d vs R %d of 240; discordant R-only %d, A-only %d, one-sided p(A worse) %.4f; greedy A %d vs R %d of 30" % (ta, tr_, ar, ra, p, n("A", "greedy"), n("R", "greedy")))
for t in ("greedy", "think"):
    for s in ("hmath-14", "hcode-10", "instr-6"):
        print("  %s %s: A %d, R %d" % (t, s, n("A", t, s), n("R", t, s)))
for a in "AR":
    xs = [x for x in P[a].values() if x["track"] == "think"]
    print("  %s: truncated %d; think completion tokens %d; panel wall %.0f s" % (a, sum(1 for x in P[a].values() if x["finish"] == "length"), sum((x.get("usage") or {}).get("completion_tokens", 0) for x in xs), sum(x.get("total_ms") or 0 for x in P[a].values()) / 1e3))
print("F3", "IQ3_S_SIGNAL" if ok1 and sig else ("NO_SIGNAL" if ok1 else "INCOMPLETE"))
PY
log "verdict: $(grep -E '^(PI|F3)' "$Q/verdict.txt" | tr '\n' '|' | cut -c1-1200)"
log "PH3_DONE"
