#!/usr/bin/env bash
# Q4-21 HX16: the sampled path, second run (v3.0.362). HX15 (fork 8) passed HX1-HX3 and HX5 (G's 126 requests equal A's: the GPU
# candidates are the host's) and failed HX6 (think decode G 6.57 vs A 7.31 ms per token, 0.90 > 0.85) and HX4 for S (followup first
# visible output 64 vs 38 ms; S accepted 1.35 drafts per round). [inferred] At temperature 1 a row holds far more than 4,096 logits
# within 20 nats of its largest, so G read most rows whole. Fork 9: with top_k a row past the cap has its span narrowed (bisection)
# until its candidates hold between top_k and 4,096, which contain its top_k exactly; receipts count the rows still read whole.
# The same arms, panels, rounds and checks as HX15 (decided before this run; fork 9's astral selftest runs first):
#   A  the deployment (h18br + REUSE_CK=8192 + TOK_CACHE + DFEED_TAIL + TOK_PAR + REUSE_TAIL=2): candidates found on the host
#   G  A + ASTRAL_Q4_GPU_SAMPLE=1: the candidates found on the GPU (the same draws)
#   S  G + ASTRAL_Q4_SPEC_SAMPLE=1: sampled requests in speculative rounds (other draws, the same distribution)
#   Client q4_http_ux2.py: think panel (effort high, temperature 1, top_p 0.95, top_k 20, fixed seeds) at 32,768 and 204,800, and
#   the greedy panel at 32,768; --grow 16. Rounds A1 G1 S1 S2 G2 A2.
#   HX1 every request 200 with a finish and its checks passed, every arm;
#   HX2 G equals A (content, tool calls, prompt_tokens) on every request of both panels; S equals A on the greedy panel;
#   HX3 tool / followup reuse >= 95% of the prompt, rewrite >= prompt - 8,192 - 512, every arm;
#   HX4 medians of the first valid output on cold / tool / followup / grow_rewrite / rewrite: G and S <= 1.02 x A + 10 ms;
#   HX5 the greedy panel's rounds and accepted drafts equal A's in G and S;
#   HX6 decode ms per token pooled over the think panel per round: median G <= 0.85 x A.
#   GPU_SAMPLE deploys on HX1-HX6. SPEC_SAMPLE deploys on HX1-HX6 and S's think decode median <= 0.95 x G's.
# usage (from $LAB): (setsid bash scratch/q4_hux16_gate.sh <package commit> <fork commit, full> <bundle, absolute> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/hux16_gate"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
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
( cd src/q4m0 && ASTRAL_Q4_TOK_TEST_JSON="$M/tokenizer-compat/tokenizer.json" ASTRAL_Q4_TOK_TEST_TEXT="$CORPUS" B cargo test --release -j 2 -p astral-api qwen4chat -- --nocapture > "$Q/test_api.log" 2>&1 ); trc=$?
log "cargo test astral-api qwen4chat rc=$trc: $(grep -E '^test result' "$Q/test_api.log" | tail -1); $(grep -E '^par_pieces_keep_real_ids' "$Q/test_api.log")"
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
armenv() {
  local e="$H18 $SD ASTRAL_Q4_REUSE=1 ASTRAL_Q4_REUSE_CK=8192 ASTRAL_Q4_TOK_CACHE=1 ASTRAL_Q4_DFEED_TAIL=1 ASTRAL_Q4_TOK_PAR=1 ASTRAL_Q4_REUSE_TAIL=2"
  case $1 in A) echo "$e" ;; G) echo "$e ASTRAL_Q4_GPU_SAMPLE=1" ;; S) echo "$e ASTRAL_Q4_GPU_SAMPLE=1 ASTRAL_Q4_SPEC_SAMPLE=1" ;; esac
}
binof() { echo "$F"; }
arm() {  # arm, round
  local a=$1 r=$2 S SP up used
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$a $r: GPU busy ($used MiB used)"; return; }
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 200 > "$Q/mem_${a}_$r" 2>/dev/null &
  S=$!
  env $(armenv $a) ASTRAL_REQUEST_LOG="$Q/reqlog_${a}_$r.jsonl" "$(binof $a)" serve-qwen4 "$M" --draft "$D" --ctx 206848 --tmax 4096 --port 8794 \
      > "$Q/serve_${a}_$r.log" 2>&1 &
  SP=$!
  up=1; for _ in $(seq 1 200); do curl -sf localhost:8794/health > /dev/null && { up=0; break; }; kill -0 $SP 2>/dev/null || break; sleep 2; done
  if [ $up = 0 ]; then
    curl -sf -m 120 localhost:8794/v1/chat/completions -H 'Content-Type: application/json' \
      -d '{"model":"qwen4","messages":[{"role":"user","content":"Say hello."}],"max_tokens":8,"temperature":0,"reasoning_effort":"off"}' > /dev/null
    sleep 10
    for n in 32768 204800; do
      timeout 3600 python3 -IB scratch/q4_http_ux2.py http://localhost:8794 "$CORPUS" $n "hx16-t-r$r-$n" "$Q/ux_${a}_$r.jsonl" --think --grow 16 --answer-tokens 4096 >> "$Q/ux.err" 2>&1
      log "$a r$r think $n rc=$?"
    done
    timeout 1800 python3 -IB scratch/q4_http_ux2.py http://localhost:8794 "$CORPUS" 32768 "hx16-g-r$r" "$Q/ux_${a}_$r.jsonl" --grow 16 >> "$Q/ux.err" 2>&1
    log "$a r$r greedy 32768 rc=$?"
  else log "$a r$r: server did not come up: $(tail -2 "$Q/serve_${a}_$r.log" | tr '\n' ' ')"; fi
  kill $SP 2>/dev/null; wait $SP 2>/dev/null; kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$a r$r peak $(sort -n "$Q/mem_${a}_$r" | tail -1) MiB"
  g "${a}_$r"
}
g before
used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB used)"; exit 1; }
timeout 900 nice -n 10 "$F" selftest > "$Q/selftest.log" 2>&1; src=$?
log "selftest rc=$src: $(grep -cE '^FAIL' "$Q/selftest.log") FAIL; $(grep -E 'sample_cand' "$Q/selftest.log" | cut -c1-80 | tr '\n' ' ')"
[ $src = 0 ] && ! grep -qE '^FAIL' "$Q/selftest.log" || { log "selftest failed: not timing"; exit 1; }
arm A 1; arm G 1; arm S 1; arm S 2; arm G 2; arm A 2
g after
python3 -IB - "$Q" > "$Q/verdict.txt" 2>&1 <<'PY'
import json, os, statistics, sys
q = sys.argv[1]
def lines(p):
    try: return [json.loads(l) for l in open(p) if l.strip()]
    except (OSError, ValueError): return []
ARMS, RS = ("A", "G", "S"), (1, 2)
recs = {}
for a in ARMS:
    for r in RS:
        ev = {}
        for x in lines(os.path.join(q, "reqlog_%s_%d.jsonl" % (a, r))):
            if x.get("event") == "request_end":
                ev[x.get("request_id")] = x.get("data") or {}
        seen = {}
        for x in lines(os.path.join(q, "ux_%s_%d.jsonl" % (a, r))):
            k = (x["panel"], x["tokens_target"], x["req"])
            i = seen.get(k, 0); seen[k] = i + 1
            name = "grow%02d" % i if x["req"] == "grow" else x["req"]
            e = ev.get(x["id"]) or {}
            x.update(reuse=e.get("reuse"), reused=e.get("reused_tokens"), srv_prefill_ms=e.get("prefill_ms"), decode_ms=e.get("decode_ms"), rounds=e.get("rounds"), accepted=e.get("accepted"), mode=e.get("mode"), full_rows=e.get("sample_full_rows"))
            recs[(a, r, x["panel"], x["tokens_target"], name)] = x
reqs = ["cold", "tool", "followup"] + ["grow%02d" % i for i in range(16)] + ["grow_rewrite", "rewrite"]
keys = [("think", n, q2) for n in (32768, 204800) for q2 in reqs] + [("greedy", 32768, q2) for q2 in reqs]
nall = len(ARMS) * len(RS) * len(keys)
pt = lambda x: (x.get("usage") or {}).get("prompt_tokens") or 0
ok1 = len(recs) == nall and all(x["status"] == 200 and x["finish"] in ("stop", "tool_calls", "length") and (x["check"] or {}).get("pass") for x in recs.values())
bad1 = [k for k, x in recs.items() if not (x["status"] == 200 and (x["check"] or {}).get("pass"))]
print("HX1", "PASS" if ok1 else "FAIL", "%d of %d requests, all 200 with their checks passed: %s; failed: %s" % (len(recs), nall, ok1, bad1[:12]))
same = lambda x, y: x["content_sha"] == y["content_sha"] and x["tools_sha"] == y["tools_sha"] and pt(x) == pt(y)
eqG = [k for k in keys for r in RS if not (("A", r) + k in recs and ("G", r) + k in recs and same(recs[("A", r) + k], recs[("G", r) + k]))]
eqS = [k for k in keys if k[0] == "greedy" for r in RS if not (("A", r) + k in recs and ("S", r) + k in recs and same(recs[("A", r) + k], recs[("S", r) + k]))]
print("HX2", "PASS" if not eqG and not eqS else "FAIL", "G = A in %d of %d; S = A (greedy) in %d of %d; different: G %s S %s" % (2 * len(keys) - len(eqG), 2 * len(keys), 42 - len(eqS), 42, eqG[:8], eqS[:8]))
bad3 = []
for k, x in recs.items():
    need = {"tool": 0.95 * pt(x), "followup": 0.95 * pt(x), "rewrite": pt(x) - 8192 - 512}.get(k[4])
    if need is not None and not (x["reused"] is not None and x["reused"] >= need):
        bad3.append("%s r%d %s %d %s %s/%s" % (k[0], k[1], k[2], k[3], k[4], x["reused"], pt(x)))
print("HX3", "PASS" if not bad3 else "FAIL", "reuse below the floor: %s" % (bad3 or "none"))
def med(a, k, f):
    v = [recs[(a, r) + k][f] for r in RS if (a, r) + k in recs and recs[(a, r) + k][f] is not None]
    return statistics.median(v) if len(v) == len(RS) else None
ok4, rows = True, []
for k in keys:
    if k[2] not in ("cold", "tool", "followup", "grow_rewrite", "rewrite"):
        continue
    ma = med("A", k, "first_valid_ms")
    for b in ("G", "S"):
        mb = med(b, k, "first_valid_ms")
        good = ma is not None and mb is not None and mb <= 1.02 * ma + 10
        ok4 = ok4 and good
        if not good or k[2] in ("cold", "tool"):
            rows.append("%s %s %d %s %s vs %s%s" % (b, k[0], k[1], k[2], "-" if mb is None else "%.0f" % mb, "-" if ma is None else "%.0f" % ma, "" if good else " (over)"))
print("HX4", "PASS" if ok4 else "FAIL", "first valid output vs A: " + "; ".join(rows))
neq5 = [(b,) + k for b in ("G", "S") for k in keys if k[0] == "greedy" for r in RS if not (("A", r) + k in recs and (b, r) + k in recs and recs[("A", r) + k]["rounds"] is not None
        and (recs[("A", r) + k]["rounds"], recs[("A", r) + k]["accepted"]) == (recs[(b, r) + k]["rounds"], recs[(b, r) + k]["accepted"]))]
print("HX5", "PASS" if not neq5 else "FAIL", "greedy rounds and accepted equal but for %s" % (neq5[:8] or "none"))
def pooled(a, r):
    ms = tok = 0
    for k in keys:
        x = recs.get((a, r) + k)
        if k[0] != "think" or x is None or x.get("decode_ms") is None:
            continue
        ms += x["decode_ms"]; tok += (x.get("usage") or {}).get("completion_tokens") or 0
    return ms / tok if tok else None
p6 = {a: [v for v in (pooled(a, r) for r in RS) if v is not None] for a in ARMS}
m6 = {a: statistics.median(v) if len(v) == len(RS) else None for a, v in p6.items()}
ok6 = None not in (m6["A"], m6["G"]) and m6["G"] <= 0.85 * m6["A"]
print("HX6", "PASS" if ok6 else "FAIL", "think decode ms per token per round: " + "; ".join("%s %s" % (a, ["%.2f" % v for v in p6[a]]) for a in ARMS))
base = ok1 and not eqG and not eqS and not bad3 and ok4 and not neq5 and ok6
print("HX1-6", "PASS" if base else "FAIL")
spec = base and m6["S"] is not None and m6["S"] <= 0.95 * m6["G"]
acc = [(recs[("S", r) + k]["accepted"], recs[("S", r) + k]["rounds"]) for k in keys if k[0] == "think" for r in RS if ("S", r) + k in recs and recs[("S", r) + k]["rounds"]]
fr = {a: sum((x.get("full_rows") or 0) for k, x in recs.items() if k[0] == a and k[2] == "think") for a in ARMS}
ct = {a: sum(((x.get("usage") or {}).get("completion_tokens") or 0) for k, x in recs.items() if k[0] == a and k[2] == "think") for a in ARMS}
print("ROWS", "think rows read whole / completion tokens: " + "; ".join("%s %d / %d" % (a, fr[a], ct[a]) for a in ARMS))
print("SPEC", "PASS" if spec else "FAIL", "S think decode %s vs G %s ms per token; accepted per round %.2f" % (m6["S"], m6["G"], sum(a for a, _ in acc) / max(1, sum(r for _, r in acc))))
print()
print("%-2s %-2s %-6s %-7s %-13s %7s %7s %8s %8s %8s %6s %7s %-13s %-8s %s" % ("a", "r", "panel", "tokens", "req", "prompt", "reused", "srv_pf", "valid", "total", "compl", "ms/tk", "mode", "reuse", "check"))
for k in sorted(recs):
    x = recs[k]; u = x.get("usage") or {}
    ct = u.get("completion_tokens") or 0
    f = lambda v: "%8.0f" % v if v is not None else "%8s" % "-"
    print("%-2s %-2d %-6s %-7d %-13s %7s %7s %s %s %s %6s %7.2f %-13s %-8s %s" % (k[0], k[1], k[2], k[3], k[4], u.get("prompt_tokens"), x["reused"], f(x["srv_prefill_ms"]), f(x["first_valid_ms"]), f(x["total_ms"]), ct,
          (x["decode_ms"] or 0) / ct if ct else 0, x["mode"], x["reuse"], (x["check"] or {}).get("pass")))
PY
log "verdict: $(grep -E '^(HX|SPEC|ROWS)' "$Q/verdict.txt" | cut -c1-300 | tr '\n' '|')"
log "HUX16_DONE"
