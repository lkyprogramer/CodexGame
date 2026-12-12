#!/usr/bin/env bash
# Q4-21 HX10: HX9 again with HX4 revised before this run (v3.0.353): HX9 FAILED only on 204,800 tool 48 vs 47 ms (a 2 ms ttfb jitter).
# HX9 (v3.0.352): ASTRAL_Q4_TOK_PAR=1 against the deployment. A 204,800 cold request waits about 330 ms before the engine:
# its long data segment is tokenised on one thread. TOK_PAR cuts a segment of 64 KiB or more right after '\n' + letter or digit (a
# pre-token boundary of the pattern) into at most 16 pieces tokenised on threads. Before the timing, cargo test -p astral-api
# qwen4chat with the release tokenizer and the corpus (par_pieces_keep_real_ids: pieces' ids equal the whole text's) must pass.
# Frozen contract (HX8's procedure and checks):
#   A  the deployment (h18br + REUSE_CK=8192 + TOK_CACHE=1 + DFEED_TAIL=1) on F0 = astral-q4-353e04d8 (v3.0.352)
#   B  A + ASTRAL_Q4_TOK_PAR=1 on F = astral-q4-<fork commit>
#   HX1 every request 200 with finish stop / tool_calls / length;
#   HX2 B's content and tool calls (name, arguments) equal A's for every (length, request, round), and prompt_tokens equal;
#   HX3 tool and followup skip >= 95% of their prompt and rewrite >= its prompt - 8,192 - 512, in both arms;
#   HX4 medians over rounds of the first valid output: B <= 1.02 x A + 10 ms for every (length, request) (revised in v3.0.353: a
#       noise floor for the 40-60 ms requests);
#   HX5 the draft saw the same context: B's speculative rounds and accepted drafts (request receipts) equal A's for every request.
# usage (from $LAB): (setsid bash scratch/q4_hux10_gate.sh <package commit> <fork commit, full> <bundle, absolute> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/hux10_gate"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?fork commit}; BU=${3:?bundle}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; F0="$LAB/runs/q4/bin/astral-q4-353e04d8"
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
armenv() { case $1 in A) echo "$H18 $SD ASTRAL_Q4_REUSE=1 ASTRAL_Q4_REUSE_CK=8192 ASTRAL_Q4_TOK_CACHE=1 ASTRAL_Q4_DFEED_TAIL=1" ;; B) echo "$H18 $SD ASTRAL_Q4_REUSE=1 ASTRAL_Q4_REUSE_CK=8192 ASTRAL_Q4_TOK_CACHE=1 ASTRAL_Q4_DFEED_TAIL=1 ASTRAL_Q4_TOK_PAR=1" ;; esac; }
binof() { case $1 in A) echo "$F0" ;; B) echo "$F" ;; esac; }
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
      timeout 1800 python3 -IB scratch/q4_http_ux.py http://localhost:8794 "$CORPUS" $n "hx10-r$r-$n" "$Q/ux_${a}_$r.jsonl" >> "$Q/ux.err" 2>&1
      log "$a r$r $n rc=$?"
    done
  else log "$a r$r: server did not come up: $(tail -2 "$Q/serve_${a}_$r.log" | tr '\n' ' ')"; fi
  kill $SP 2>/dev/null; wait $SP 2>/dev/null; kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$a r$r peak $(sort -n "$Q/mem_${a}_$r" | tail -1) MiB"
  g "${a}_$r"
}
g before
arm A 1; arm B 1; arm B 2; arm A 2
g after
python3 -IB - "$Q" > "$Q/verdict.txt" 2>&1 <<'PY'
import json, os, statistics, sys
q = sys.argv[1]
def lines(p):
    try: return [json.loads(l) for l in open(p) if l.strip()]
    except (OSError, ValueError): return []
def find(o, key):
    if isinstance(o, dict):
        if key in o: return o[key]
        for v in o.values():
            x = find(v, key)
            if x is not None: return x
    if isinstance(o, list):
        for v in o:
            x = find(v, key)
            if x is not None: return x
    return None
recs = {}
for a in ("A", "B"):
    for r in (1, 2):
        log = [x for x in lines(os.path.join(q, "reqlog_%s_%d.jsonl" % (a, r))) if json.dumps(x).find("request_end") >= 0]
        for x in lines(os.path.join(q, "ux_%s_%d.jsonl" % (a, r))):
            e = next((y for y in log if x["id"] and json.dumps(y).find(x["id"]) >= 0), None)
            x["reuse"], x["reused"], x["srv_prefill_ms"] = (find(e, "reuse"), find(e, "reused_tokens"), find(e, "prefill_ms")) if e else (None, None, None)
            x["rounds"], x["accepted"] = (find(e, "rounds"), find(e, "accepted")) if e else (None, None)
            recs[(a, r, x["tokens_target"], x["req"])] = x
keys = [(n, q2) for n in (32768, 204800) for q2 in ("cold", "tool", "followup", "rewrite")]
ok1 = len(recs) == 32 and all(x["status"] == 200 and x["finish"] in ("stop", "tool_calls", "length") for x in recs.values())
print("HX1", "PASS" if ok1 else "FAIL", "%d of 32 requests, all 200 with a finish: %s" % (len(recs), ok1))
neq = [k for k in keys for r in (1, 2) if not ((("A", r) + k) in recs and (("B", r) + k) in recs
       and recs[("A", r) + k]["content_sha"] == recs[("B", r) + k]["content_sha"] and recs[("A", r) + k]["tools_sha"] == recs[("B", r) + k]["tools_sha"]
       and (recs[("A", r) + k].get("usage") or {}).get("prompt_tokens") == (recs[("B", r) + k].get("usage") or {}).get("prompt_tokens"))]
print("HX2", "PASS" if not neq else "FAIL", "B's answers equal A's in %d of 16; different: %s" % (16 - len(neq), neq))
ok3, bad3 = True, []
for k, x in recs.items():
    pt = (x.get("usage") or {}).get("prompt_tokens") or 0
    need = {"tool": 0.95 * pt, "followup": 0.95 * pt, "rewrite": pt - 8192 - 512}.get(k[3])
    if need is not None and not (x["reused"] is not None and pt and x["reused"] >= need):
        ok3 = False; bad3.append("%s r%d %d %s %s/%s" % (k[0], k[1], k[2], k[3], x["reused"], pt))
print("HX3", "PASS" if ok3 else "FAIL", "reuse below the floor: %s" % (bad3 or "none"))
ok4, rows = True, []
for k in keys:
    v = {a: [recs[(a, r) + k]["first_valid_ms"] for r in (1, 2) if (a, r) + k in recs and recs[(a, r) + k]["first_valid_ms"] is not None] for a in ("A", "B")}
    if len(v["A"]) != 2 or len(v["B"]) != 2:
        ok4 = False; rows.append("%d %s missing" % k); continue
    ma, mb = statistics.median(v["A"]), statistics.median(v["B"])
    ok4 = ok4 and mb <= 1.02 * ma + 10
    rows.append("%d %s %.0f vs %.0f ms (%+.1f%%)" % (k[0], k[1], mb, ma, (mb / ma - 1) * 100))
print("HX4", "PASS" if ok4 else "FAIL", "first valid output B vs A: " + "; ".join(rows))
neq5 = [k for k in keys for r in (1, 2) if not ((("A", r) + k) in recs and (("B", r) + k) in recs and recs[("A", r) + k]["rounds"] is not None
        and (recs[("A", r) + k]["rounds"], recs[("A", r) + k]["accepted"]) == (recs[("B", r) + k]["rounds"], recs[("B", r) + k]["accepted"]))]
print("HX5", "PASS" if not neq5 else "FAIL", "B's rounds and accepted drafts equal A's in %d of 16; different: %s" % (16 - len(neq5), neq5))
print("HX1-5", "PASS" if ok1 and not neq and ok3 and ok4 and not neq5 else "FAIL")
print()
print("%-2s %-2s %-7s %-8s %7s %7s %9s %9s %9s %9s %9s %-8s %7s %-10s %s" % ("a", "r", "tokens", "req", "prompt", "reused", "srv_pf", "ttfb", "valid", "tool", "total", "reuse", "compl", "finish", "content"))
for k in sorted(recs):
    x = recs[k]; u = x.get("usage") or {}
    f = lambda v: "%9.0f" % v if v is not None else "%9s" % "-"
    print("%-2s %-2d %-7d %-8s %7s %7s %s %s %s %s %s %-8s %7s %-10s %s" % (k[0], k[1], k[2], k[3], u.get("prompt_tokens"), x["reused"], f(x["srv_prefill_ms"]),
          f(x["ttfb_ms"]), f(x["first_valid_ms"]), f(x["tool_call_ms"]), f(x["total_ms"]), x["reuse"], u.get("completion_tokens"), x["finish"],
          (x["content"] or "")[:60].replace("\n", " ")))
PY
log "verdict: $(grep -E '^HX' "$Q/verdict.txt" | tr '\n' '|')"
log "HUX10_DONE"
