#!/usr/bin/env bash
# Q4-21 SW (v3.0.373): Swift attention overlay on H-S, exploration (a deploy would need its own UX gate and a larger quality panel).
# Swift-Qwen4-35B-A3B (ukisai, b4be5d4) differs from Qwen4-35B-A3B only in 130 attention projections (BF16 diff, v3.0.361); its card
# claims about half the thinking tokens at equal or better scores. Fork 14 adds ASTRAL_Q4_OVERLAY. Same binary in both arms:
#   H  the deployment (v3.0.372)      W  H + ASTRAL_Q4_OVERLAY=<the 130 Swift tensors> (quantised to Q8_0 by the load, as the rest)
# Client q4_task_panel.py (28 items, greedy + think seeds 1-3, max_tokens 4096), as P-G. Decided before the run:
#   SW1 W's load reports "+ overlay 130"; every request 200;
#   SW2 per track W passes >= H passes - max(2, ceil(0.1 N)) (the P-G rule);
#   SW3 W's think completion tokens (sum over the 84 think requests) <= 0.85 x H's.
#   SW1-SW3 make Swift a deploy candidate (next: the UX gate and a larger panel); otherwise it is recorded and dropped.
# usage (from $LAB): (setsid bash scratch/q4_sw_gate.sh <package commit> <fork commit, full> <bundle, absolute> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/sw_gate"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?fork commit}; BU=${3:?bundle}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; F0="$F"
CORPUS="$LAB/runs/t17/inputs/corpus.txt"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
git -C src/astral fetch -q "$BU" +q4-m0:refs/heads/q4-m0; sleep 2
bash scratch/q4_precheck.sh "$BU" "$FC" "$Q/precheck" > "$Q/precheck.out" 2>&1
log "precheck rc=$?: $(grep -E '^(fmt|clippy|diag)' "$Q/precheck/precheck.txt" 2>/dev/null | tr '\n' ' ')"
bash scratch/safe_io.sh || { log "timing phase: not building"; exit 1; }
B() { CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" \
      CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" nice -n 19 "$@"; }
( cd src/q4m0 && [ "$(git rev-parse HEAD)" = "$FC" ] && B cargo build --release -j 2 -p astral-cli > "$Q/build.log" 2>&1 \
    && cp -p "$LAB/build/q4m0-target/release/astral" "$F" ) || { log "build failed (build.log)"; exit 1; }
[ -x "$F" ] && [ -x "$F0" ] || { log "missing binary"; exit 1; }
log "package $PC; F $FC $(sha256sum "$F" | cut -c1-16); F0 $(sha256sum "$F0" | cut -c1-16)"
( cd src/q4m0 && ASTRAL_Q4_TOK_TEST_JSON="$M/tokenizer-compat/tokenizer.json" ASTRAL_Q4_TOK_TEST_TEXT="$CORPUS" B cargo test --release -j 2 -p astral-api -- --nocapture > "$Q/test_api.log" 2>&1 ); trc=$?
log "cargo test astral-api rc=$trc: $(grep -E '^test result' "$Q/test_api.log" | tail -1); $(grep -E '^par_pieces_keep_real_ids' "$Q/test_api.log")"
[ $trc = 0 ] && grep -q '^par_pieces_keep_real_ids: [0-9]* ids equal' "$Q/test_api.log" || { log "test failed or skipped: not timing"; exit 1; }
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
cp -p scratch/q4_task_panel.py "$Q/" 2>/dev/null
python3 -IB scratch/q4_task_panel.py --self-check > "$Q/self_check.json" || { log "self-check failed"; exit 1; }
armenv() {
  local e="$H18 $SD ASTRAL_Q4_REUSE=1 ASTRAL_Q4_REUSE_CK=8192 ASTRAL_Q4_TOK_CACHE=1 ASTRAL_Q4_DFEED_TAIL=1 ASTRAL_Q4_TOK_PAR=1 ASTRAL_Q4_REUSE_TAIL=2 ASTRAL_Q4_GPU_SAMPLE=1 ASTRAL_Q4_SPEC_SAMPLE=1 ASTRAL_Q4_PLE_WARM=1"
  case $1 in H) echo "$e" ;; W) echo "$e ASTRAL_Q4_OVERLAY=$OV" ;; esac
}
arm() {
  local a=$1 SP up used
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$a: GPU busy ($used MiB used)"; return; }
  env $(armenv $a) ASTRAL_REQUEST_LOG="$Q/reqlog_$a.jsonl" "$F" serve-qwen4 "$M" --draft "$D" --ctx 206848 --tmax 4096 --port 8794 > "$Q/serve_$a.log" 2>&1 &
  SP=$!
  up=1; for _ in $(seq 1 600); do curl -sf localhost:8794/health > /dev/null && { up=0; break; }; kill -0 $SP 2>/dev/null || break; sleep 1; done
  if [ $up = 0 ]; then
    log "$a up: $(grep -iE 'dense|overlay' "$Q/serve_$a.log" | head -2 | cut -c1-200 | tr '\n' ' ')"
    timeout 14400 python3 -IB scratch/q4_task_panel.py http://localhost:8794 "$CORPUS" $a "$Q/pg_$a.jsonl" --seeds 3 --max-tokens 4096 > "$Q/panel_$a.out" 2>&1
    log "$a panel rc=$?: $(tail -1 "$Q/panel_$a.out" | cut -c1-200)"
  else log "$a: server did not come up: $(tail -2 "$Q/serve_$a.log" | tr '\n' ' ')"; fi
  kill $SP 2>/dev/null; wait $SP 2>/dev/null
  g "$a"
}
g before
used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB used)"; exit 1; }
arm H; arm W
g after
python3 -IB - "$Q" > "$Q/verdict.txt" 2>&1 <<'PY'
import collections, json, math, os, sys
q = sys.argv[1]
def lines(p):
    try: return [json.loads(l) for l in open(p) if l.strip()]
    except (OSError, ValueError): return []
R = {a: {(x["track"], x["seed"], x["item"]): x for x in lines(os.path.join(q, "pg_%s.jsonl" % a))} for a in ("H", "W")}
shas = {x["items_sha256"] for a in R for x in R[a].values()}
print("items sha256", sorted(shas))
err = [(a,) + k for a in R for k, x in R[a].items() if (x["why"] or "").startswith("error")]
n_ok = all(len(R[a]) == 112 for a in R)
print("PG1", "PASS" if n_ok and not err and len(shas) == 1 else "FAIL", "records H %d W %d (112 each); errors %s" % (len(R["H"]), len(R["W"]), err[:6]))
ok2 = True
for tr, N in (("greedy", 28), ("think", 84)):
    keys = sorted(k for k in R["W"] if k[0] == tr)
    h = sum(R["H"].get(k, {}).get("pass", False) for k in keys); r = sum(R["W"][k]["pass"] for k in keys)
    tol = max(2, math.ceil(0.1 * N)); good = r >= h - tol  # SW2: the candidate W (r) against the deployment H (h) and len(keys) == N
    ok2 &= good
    hw = [k for k in keys if R["H"].get(k, {}).get("pass") and not R["W"][k]["pass"]]
    rw = [k for k in keys if not R["H"].get(k, {}).get("pass") and R["W"][k]["pass"]]
    m = len(hw) + len(rw); p = min(1.0, 2 * sum(math.comb(m, i) for i in range(0, min(len(hw), len(rw)) + 1)) / 2 ** m) if m else 1.0
    print("PG2 %s %s H %d / %d vs W %d / %d (tolerance %d); H only %s; W only %s; sign test p %.3f" % (tr, "PASS" if good else "SIGNAL", h, N, r, N, tol, [k[2] + ("/s%s" % k[1] if k[1] else "") for k in hw], [k[2] + ("/s%s" % k[1] if k[1] else "") for k in rw], p))
    by = collections.defaultdict(lambda: [0, 0, 0])
    for k in keys:
        s = R["W"][k]["suite"]; by[s][0] += R["H"].get(k, {}).get("pass", False); by[s][1] += R["W"][k]["pass"]; by[s][2] += 1
    print("  suites %s: " % tr + "; ".join("%s H %d W %d of %d" % (s, *v) for s, v in by.items()))
    if tr == "greedy":
        same = sum(R["H"].get(k, {}).get("content_sha") == R["W"][k]["content_sha"] for k in keys)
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
ov = "+ overlay 130" in open(os.path.join(q, "serve_W.log")).read() if os.path.exists(os.path.join(q, "serve_W.log")) else False
print("SW1", "PASS" if ov and n_ok and not err else "FAIL", "overlay reported %s; records complete %s; errors %d" % (ov, n_ok, len(err)))
print("SW2", "PASS" if ok2 else "FAIL", "(the PG2 lines above, W in place of R0)")
tk = {a: sum((x.get("usage") or {}).get("completion_tokens", 0) for x in R[a].values() if x["track"] == "think") for a in R}
rc = {a: sum(x.get("reasoning_chars", 0) for x in R[a].values() if x["track"] == "think") for a in R}
r3 = tk["W"] / tk["H"] if tk["H"] else 9
print("SW3", "PASS" if r3 <= 0.85 else "FAIL", "think completion tokens W %d vs H %d (%.3f); reasoning chars W %d vs H %d" % (tk["W"], tk["H"], r3, rc["W"], rc["H"]))
print("SW", "CANDIDATE" if ov and n_ok and not err and ok2 and r3 <= 0.85 else "NOT_A_CANDIDATE")
PY
log "verdict: $(grep -E '^(SW|PG2|items)' "$Q/verdict.txt" | tr '\n' '|' | cut -c1-1200)"
log "SW_DONE"
