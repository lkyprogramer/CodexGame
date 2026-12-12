#!/usr/bin/env bash
# Q4-21 HX12 (v3.0.357): baseline of HTTP gate v2 (q4_http_ux2.py: task checks, growth then rewrite, thinking + sampled) on the
# deployment, one arm. Audit F2 (the v1 gate judged only equality between arms), F4 (the default client path, effort high and the
# model card's sampling, was never measured) and F5 (a session growing in small appends takes no marks) on real requests.
#   F = astral-q4-<fork commit> (deployment = 85c0ba6 + the audit F1/F6 fixes); environment = the deployment (v3.0.356).
#   Runs on one server after a warm-up: greedy 32,768 and 204,800 (--grow 16), then think 32,768 and 204,800 (--answer-tokens 4096).
#   Read: each request's check, first valid output, completion, reuse and mode from the receipts. Not a pass/fail gate: the
#   baseline the next HX gates compare against; a failed check is a finding.
# usage (from $LAB): (setsid bash scratch/q4_hux12_gate.sh <package commit> <fork commit, full> <bundle, absolute> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/hux12_gate"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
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
armenv() { echo "$H18 $SD ASTRAL_Q4_REUSE=1 ASTRAL_Q4_REUSE_CK=8192 ASTRAL_Q4_TOK_CACHE=1 ASTRAL_Q4_DFEED_TAIL=1 ASTRAL_Q4_TOK_PAR=1"; }
g before
used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB used)"; exit 1; }
nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 200 > "$Q/mem" 2>/dev/null &
S=$!
env $(armenv) ASTRAL_REQUEST_LOG="$Q/reqlog.jsonl" "$F" serve-qwen4 "$M" --draft "$D" --ctx 206848 --tmax 4096 --port 8794 > "$Q/serve.log" 2>&1 &
SP=$!
up=1; for _ in $(seq 1 200); do curl -sf localhost:8794/health > /dev/null && { up=0; break; }; kill -0 $SP 2>/dev/null || break; sleep 2; done
if [ $up = 0 ]; then
  curl -sf -m 120 localhost:8794/v1/chat/completions -H 'Content-Type: application/json' \
    -d '{"model":"qwen4","messages":[{"role":"user","content":"Say hello."}],"max_tokens":8,"temperature":0,"reasoning_effort":"off"}' > /dev/null
  sleep 10
  for n in 32768 204800; do
    timeout 3600 python3 -IB scratch/q4_http_ux2.py http://localhost:8794 "$CORPUS" $n "hx12-g-$n" "$Q/ux_greedy.jsonl" --grow 16 >> "$Q/ux.err" 2>&1; log "greedy $n rc=$?"
  done
  for n in 32768 204800; do
    timeout 5400 python3 -IB scratch/q4_http_ux2.py http://localhost:8794 "$CORPUS" $n "hx12-t-$n" "$Q/ux_think.jsonl" --think --grow 16 --answer-tokens 4096 >> "$Q/ux.err" 2>&1; log "think $n rc=$?"
  done
else log "server did not come up: $(tail -2 "$Q/serve.log" | tr '\n' ' ')"; fi
kill $SP 2>/dev/null; wait $SP 2>/dev/null; kill $S 2>/dev/null; wait $S 2>/dev/null
log "peak $(sort -n "$Q/mem" | tail -1) MiB"
g after
python3 -IB - "$Q" > "$Q/summary.txt" 2>&1 <<'PY'
import json, os, sys
q = sys.argv[1]
ev = {}
for l in open(os.path.join(q, "reqlog.jsonl")):
    x = json.loads(l)
    if x.get("event") == "request_end":
        ev[x["request_id"]] = x["data"]
print("%-6s %6s %-12s %7s %7s %8s %8s %8s %8s %6s %6s %-10s %-13s %8s %-5s %s" % ("panel", "tokens", "req", "prompt", "reused", "srv_pf", "valid", "tool", "total", "compl", "ms/tk", "finish", "mode", "reuse", "check", "detail"))
for p in ("greedy", "think"):
    fp = os.path.join(q, "ux_%s.jsonl" % p)
    if not os.path.exists(fp):
        continue
    for l in open(fp):
        x = json.loads(l)
        e = ev.get(x["id"]) or {}
        u = x.get("usage") or {}
        ct = u.get("completion_tokens") or 0
        mstk = (e.get("decode_ms") or 0) / ct if ct else 0
        ck = x.get("check") or {}
        f = lambda v: "-" if v is None else "%.0f" % v
        print("%-6s %6d %-12s %7s %7s %8s %8s %8s %8s %6s %6.2f %-10s %-13s %8s %-5s %s" % (p, x["tokens_target"], x["req"], u.get("prompt_tokens"), e.get("reused_tokens"), f(e.get("prefill_ms")),
              f(x.get("first_valid_ms")), f(x.get("tool_call_ms")), f(x.get("total_ms")), ct, mstk, x.get("finish"), e.get("mode"), e.get("reuse"), ck.get("pass"), json.dumps(ck.get("detail"))[:80]))
PY
log "summary written"
log HUX12_DONE
