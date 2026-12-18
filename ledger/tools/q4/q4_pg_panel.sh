#!/usr/bin/env bash
# Q4-21 P-G (audit F3, user decision 2026-12-12): a small task-level quality panel, H-S (the deployment) vs R0, on the 4090, at a
# length both hold (about 30,000-token retrieval prompts, --ctx 40960 for R0). Exploration-sized (28 items), so the reading is a
# regression signal, not an acceptance proof [decided before the run].
#   H   the deployment (v3.0.366): fork F, h18br + SD + REUSE/TOK/DFEED/TAIL + GPU_SAMPLE + SPEC_SAMPLE, --draft, --ctx 206848
#   R0  M2a's arm k on the same binary: ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 (NVFP4 experts), --no-draft, --ctx 40960
#   Client q4_task_panel.py (items sha256 in every record): greedy once + think seeds 1-3, max_tokens 4096, both tracks per arm.
#   PG1 every request returned 200 without a stream error (failures would stay in the denominator anyway);
#   PG2 per track (greedy 28 / think 84): H passes >= R0 passes - max(2, ceil(0.1 N)); otherwise REGRESSION_SIGNAL (a larger panel
#       or the deep QCB suite comes next, not a rollback by itself). Per-suite counts, discordant pairs (item, seed) and an exact
#       sign-test p are informational.
# usage (from $LAB): (setsid bash scratch/q4_pg_panel.sh <package commit> <fork commit, full> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/pg_panel"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?fork commit}
CORPUS="$LAB/runs/t17/inputs/corpus.txt"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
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
[ -x "$F" ] || { log "missing binary"; exit 1; }
log "package $PC; F $FC $(sha256sum "$F" | cut -c1-16); client $(sha256sum scratch/q4_task_panel.py | cut -c1-16)"
python3 -IB scratch/q4_task_panel.py --self-check > "$Q/self_check.json" || { log "self-check failed"; exit 1; }
armenv() {
  case $1 in
    H) echo "$H18 $SD ASTRAL_Q4_REUSE=1 ASTRAL_Q4_REUSE_CK=8192 ASTRAL_Q4_TOK_CACHE=1 ASTRAL_Q4_DFEED_TAIL=1 ASTRAL_Q4_TOK_PAR=1 ASTRAL_Q4_REUSE_TAIL=2 ASTRAL_Q4_GPU_SAMPLE=1 ASTRAL_Q4_SPEC_SAMPLE=1" ;;
    R0) echo "ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8" ;;
  esac
}
servargs() { case $1 in H) echo "--draft $D --ctx 206848" ;; R0) echo "--no-draft --ctx 40960" ;; esac; }
arm() {
  local a=$1 S SP up used
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$a: GPU busy ($used MiB used)"; return; }
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 500 > "$Q/mem_$a" 2>/dev/null &
  S=$!
  env $(armenv $a) ASTRAL_REQUEST_LOG="$Q/reqlog_$a.jsonl" "$F" serve-qwen4 "$M" $(servargs $a) --tmax 4096 --port 8794 > "$Q/serve_$a.log" 2>&1 &
  SP=$!
  up=1; for _ in $(seq 1 300); do curl -sf localhost:8794/health > /dev/null && { up=0; break; }; kill -0 $SP 2>/dev/null || break; sleep 2; done
  if [ $up = 0 ]; then
    timeout 14400 python3 -IB scratch/q4_task_panel.py http://localhost:8794 "$CORPUS" $a "$Q/pg_$a.jsonl" --seeds 3 --max-tokens 4096 > "$Q/panel_$a.out" 2>&1
    log "$a panel rc=$?: $(tail -1 "$Q/panel_$a.out" | cut -c1-200)"
  else log "$a: server did not come up: $(tail -2 "$Q/serve_$a.log" | tr '\n' ' ')"; fi
  kill $SP 2>/dev/null; wait $SP 2>/dev/null; kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$a peak $(sort -n "$Q/mem_$a" | tail -1) MiB"
  g "$a"
}
g before
arm H; arm R0
g after
python3 -IB - "$Q" > "$Q/verdict.txt" 2>&1 <<'PY'
import collections, json, math, os, sys
q = sys.argv[1]
def lines(p):
    try: return [json.loads(l) for l in open(p) if l.strip()]
    except (OSError, ValueError): return []
R = {a: {(x["track"], x["seed"], x["item"]): x for x in lines(os.path.join(q, "pg_%s.jsonl" % a))} for a in ("H", "R0")}
shas = {x["items_sha256"] for a in R for x in R[a].values()}
print("items sha256", sorted(shas))
err = [(a,) + k for a in R for k, x in R[a].items() if (x["why"] or "").startswith("error")]
n_ok = all(len(R[a]) == 112 for a in R)
print("PG1", "PASS" if n_ok and not err and len(shas) == 1 else "FAIL", "records H %d R0 %d (112 each); errors %s" % (len(R["H"]), len(R["R0"]), err[:6]))
ok2 = True
for tr, N in (("greedy", 28), ("think", 84)):
    keys = sorted(k for k in R["R0"] if k[0] == tr)
    h = sum(R["H"].get(k, {}).get("pass", False) for k in keys); r = sum(R["R0"][k]["pass"] for k in keys)
    tol = max(2, math.ceil(0.1 * N)); good = h >= r - tol and len(keys) == N
    ok2 &= good
    hw = [k for k in keys if R["H"].get(k, {}).get("pass") and not R["R0"][k]["pass"]]
    rw = [k for k in keys if not R["H"].get(k, {}).get("pass") and R["R0"][k]["pass"]]
    m = len(hw) + len(rw); p = min(1.0, 2 * sum(math.comb(m, i) for i in range(0, min(len(hw), len(rw)) + 1)) / 2 ** m) if m else 1.0
    print("PG2 %s %s H %d / %d vs R0 %d / %d (tolerance %d); H only %s; R0 only %s; sign test p %.3f" % (tr, "PASS" if good else "SIGNAL", h, N, r, N, tol, [k[2] + ("/s%s" % k[1] if k[1] else "") for k in hw], [k[2] + ("/s%s" % k[1] if k[1] else "") for k in rw], p))
    by = collections.defaultdict(lambda: [0, 0, 0])
    for k in keys:
        s = R["R0"][k]["suite"]; by[s][0] += R["H"].get(k, {}).get("pass", False); by[s][1] += R["R0"][k]["pass"]; by[s][2] += 1
    print("  suites %s: " % tr + "; ".join("%s H %d R0 %d of %d" % (s, *v) for s, v in by.items()))
    if tr == "greedy":
        same = sum(R["H"].get(k, {}).get("content_sha") == R["R0"][k]["content_sha"] for k in keys)
        print("  greedy answers identical in text: %d of %d" % (same, N))
for a in R:
    trunc = sum(x["finish"] == "length" for x in R[a].values())
    toks = [x["usage"]["completion_tokens"] for x in R[a].values() if x.get("usage")]
    ms = [x["total_ms"] for x in R[a].values() if x.get("total_ms")]
    print("%s truncated %d; completion tokens %d; wall %.0f s" % (a, trunc, sum(toks), sum(ms) / 1e3))
for a in R:
    for k, x in sorted(R[a].items(), key=lambda kv: str(kv[0])):
        if not x["pass"]:
            print("FAILED %s %s s%s %s %s: %s" % (a, x["track"], x["seed"], x["suite"], x["item"], (x["why"] or "")[:120]))
print("PG", "NO_REGRESSION_SIGNAL" if ok2 and n_ok and not err else "REGRESSION_SIGNAL_OR_INCOMPLETE")
PY
log "verdict: $(grep -E '^(PG|items)' "$Q/verdict.txt" | tr '\n' '|' | cut -c1-900)"
log "PG_DONE"
