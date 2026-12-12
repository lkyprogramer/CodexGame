#!/usr/bin/env bash
# Q4-21 HX19b: a diagnostic rerun of HX19 on fork 13 (request timing: prompt_ms, begin_ms, first_ms; no behaviour change), v3.0.371.
# HX19 FAILED HW4 only: the history rewrite's first valid output came 54 ms later with PLE_WARM (675 / 676 vs 621 / 623 ms), 15 ms of it
# in the prefill, the rest outside it; its start times were lost (no bc on the 4090). HX19's FAIL stands. Same arms, rounds and
# criteria; the verdict adds where each request's time went. PLE_WARM deploys only if HW1-HW4 pass here.
# HX19 (fork 12, v3.0.370):
# (20.06 GiB in shards 1-6); after a server load the page cache held only part of them and a new text prefilled 3-8 % slower than
# a repeated one; with the tables resident a new text equals a repeated one. Same binary F (fork 12) in both arms:
#   A  the deployment (v3.0.366)      B  A + ASTRAL_Q4_PLE_WARM=1
# Rounds A1 B1 B2 A2; before each, shards 1-6 dropped from the page cache (posix_fadvise DONTNEED, as after a reboot), then the
# gates' warm (M, IQ, D). Per round: start (time to health), resident GiB of shards 1-6, four new 70,000-character texts
# (corpus offsets 0 / 230,000 / 460,000 / 690,000, about 20,000 tokens, max_tokens 1, greedy), then q4_http_ux2.py think 32768
# --grow 4 (the real-client check: cold / tool / followup / grow / rewrite). Decided before the run:
#   HW1 every request 200 with its checks passed; the four texts' first tokens equal between arms;
#   HW2 B resident >= 20.0 GiB of shards 1-6 once up (both rounds);
#   HW3 B prefill ms per token on the four texts (pooled, median of rounds) <= 0.98 x A;
#   HW4 B start to health <= A + 20 s (both rounds); ux2 first valid output B <= 1.02 x A + 10 ms on cold / tool / followup / rewrite.
#   PLE_WARM deploys on HW1-HW4.
# usage (from $LAB): (setsid bash scratch/q4_hux19b_gate.sh <package commit> <fork commit, full> <bundle, absolute> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/hux19b_gate"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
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
armenv() {
  local e="$H18 $SD ASTRAL_Q4_REUSE=1 ASTRAL_Q4_REUSE_CK=8192 ASTRAL_Q4_TOK_CACHE=1 ASTRAL_Q4_DFEED_TAIL=1 ASTRAL_Q4_TOK_PAR=1 ASTRAL_Q4_REUSE_TAIL=2 ASTRAL_Q4_GPU_SAMPLE=1 ASTRAL_Q4_SPEC_SAMPLE=1"
  case $1 in A) echo "$e" ;; B) echo "$e ASTRAL_Q4_PLE_WARM=1" ;; esac
}
res() { fincore -b -n -o RES "$M"/model-0000[1-6]-of-00011.safetensors | awk '{r+=$1} END {printf "%.2f", r/2^30}'; }
drop16() { python3 -IB - "$M"/model-0000[1-6]-of-00011.safetensors <<'PY'
import os, sys
for f in sys.argv[1:]:
    fd = os.open(f, os.O_RDONLY); os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED); os.close(fd)
PY
}
req() {  # arm, round, offset
  python3 -IB - "$CORPUS" "$3" "$1" "$2" "$Q/texts.jsonl" <<'PY'
import json, sys, time, urllib.request
c, off, a, r, out = open(sys.argv[1], encoding="utf-8").read(), int(sys.argv[2]), sys.argv[3], int(sys.argv[4]), sys.argv[5]
body = {"model": "qwen4", "messages": [{"role": "user", "content": c[off:off + 70000] + "\n\nSummarise the text above in one sentence."}],
        "max_tokens": 1, "temperature": 0, "reasoning_effort": "off"}
t0 = time.monotonic()
x = json.load(urllib.request.urlopen(urllib.request.Request("http://localhost:8794/v1/chat/completions", data=json.dumps(body).encode(),
                                                           headers={"Content-Type": "application/json"}), timeout=600))
ch = (x.get("choices") or [{}])[0].get("message") or {}
open(out, "a").write(json.dumps({"arm": a, "round": r, "offset": off, "ms": (time.monotonic() - t0) * 1e3, "usage": x.get("usage"),
                                 "first": (ch.get("content") or "") + (ch.get("reasoning_content") or "")}, ensure_ascii=False) + "\n")
PY
}
arm() {  # arm, round
  local a=$1 r=$2 SP up used t0 st
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$a $r: GPU busy ($used MiB used)"; return; }
  drop16; log "$a r$r after drop: $(res) GiB"
  ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" "$D"/*.safetensors > /dev/null; log "$a r$r after warm: $(res) GiB"
  t0=$(date +%s%N)
  env $(armenv $a) ASTRAL_REQUEST_LOG="$Q/reqlog_${a}_$r.jsonl" "$F" serve-qwen4 "$M" --draft "$D" --ctx 206848 --tmax 4096 --port 8794 > "$Q/serve_${a}_$r.log" 2>&1 &
  SP=$!
  up=1; for _ in $(seq 1 600); do curl -sf localhost:8794/health > /dev/null && { up=0; break; }; kill -0 $SP 2>/dev/null || break; sleep 0.5; done
  st=$(( ($(date +%s%N) - t0) / 1000000 ))
  if [ $up = 0 ]; then
    log "$a r$r up in $st ms; resident $(res) GiB; $(grep -E 'PLE tables read' "$Q/serve_${a}_$r.log" | cut -c1-120)"
    echo "{\"arm\": \"$a\", \"round\": $r, \"start_ms\": $st, \"resident_gib\": $(res)}" >> "$Q/start.jsonl"
    for off in 0 230000 460000 690000; do req $a $r $off; done
    log "$a r$r texts done; resident $(res) GiB"
    timeout 1800 python3 -IB scratch/q4_http_ux2.py http://localhost:8794 "$CORPUS" 32768 "hx19b-t-r$r" "$Q/ux_${a}_$r.jsonl" --think --grow 4 --answer-tokens 4096 >> "$Q/ux.err" 2>&1
    log "$a r$r ux2 think 32768 rc=$?"
  else log "$a r$r: server did not come up: $(tail -2 "$Q/serve_${a}_$r.log" | tr '\n' ' ')"; fi
  kill $SP 2>/dev/null; wait $SP 2>/dev/null
  g "${a}_$r"
}
g before
used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB used)"; exit 1; }
arm A 1; arm B 1; arm B 2; arm A 2
g after
python3 -IB - "$Q" > "$Q/verdict.txt" 2>&1 <<'PY'
import json, os, statistics, sys
q = sys.argv[1]
def lines(p):
    try: return [json.loads(l) for l in open(p) if l.strip()]
    except (OSError, ValueError): return []
T = lines(os.path.join(q, "texts.jsonl")); S = {(x["arm"], x["round"]): x for x in lines(os.path.join(q, "start.jsonl"))}
srv = {}
for a in "AB":
    for r in (1, 2):
        ends = [x["data"] for x in lines(os.path.join(q, "reqlog_%s_%d.jsonl" % (a, r))) if x.get("event") == "request_end"]
        srv[(a, r)] = ends
ok1 = len(T) == 16 and all(x["usage"] for x in T)
firsts = {}
for x in T: firsts.setdefault(x["offset"], set()).add(x["first"])
ok1 &= all(len(v) == 1 for v in firsts.values())
U = {}
for a in "AB":
    for r in (1, 2):
        for x in lines(os.path.join(q, "ux_%s_%d.jsonl" % (a, r))):
            U.setdefault((a, r), []).append(x)
uxok = all(x.get("status") == 200 and (x.get("check") or {}).get("pass") for v in U.values() for x in v) and len(U) == 4
print("HW1", "PASS" if ok1 and uxok else "FAIL", "texts %d of 16, first tokens equal per text %s; ux2 requests %d all passed %s" % (len(T), all(len(v) == 1 for v in firsts.values()), sum(len(v) for v in U.values()), uxok))
res = {k: v["resident_gib"] for k, v in S.items()}
print("HW2", "PASS" if all(res.get(("B", r), 0) >= 20.0 for r in (1, 2)) else "FAIL", "resident GiB of shards 1-6 once up: %s" % {"%s%d" % k: v for k, v in sorted(res.items())})
def per_tok(a, r):
    # the four texts are the first four requests after the warm-up "hello"; server prefill ms per prompt token
    big = [d for d in srv[(a, r)] if d.get("prompt_tokens", 0) > 10000][:4]
    return sum(d["prefill_ms"] for d in big) * 1e3 / max(1, sum(d["prompt_tokens"] for d in big)), [round(d["prefill_ms"]) for d in big]
pt = {(a, r): per_tok(a, r) for a in "AB" for r in (1, 2)}
ma, mb = statistics.median(pt[("A", r)][0] for r in (1, 2)), statistics.median(pt[("B", r)][0] for r in (1, 2))
print("HW3", "PASS" if mb <= 0.98 * ma else "FAIL", "prefill us per token A %.1f B %.1f (%.3f); rounds %s" % (ma, mb, mb / ma, {"%s%d" % k: ("%.1f" % v[0], v[1]) for k, v in sorted(pt.items())}))
st = {k: v["start_ms"] / 1e3 for k, v in S.items()}
ok4 = all(st.get(("B", r), 1e9) <= max(st.get(("A", 1), 0), st.get(("A", 2), 0)) + 20 for r in (1, 2))
over = []
fv = {}
for (a, r), v in U.items():
    for x in v:
        if x["req"] in ("cold", "tool", "followup", "rewrite") and x.get("first_valid_ms") is not None:
            fv.setdefault((a, x["req"]), []).append(x["first_valid_ms"])
for k in ("cold", "tool", "followup", "rewrite"):
    A, B = fv.get(("A", k)), fv.get(("B", k))
    if not A or not B: over.append("%s missing" % k); continue
    a, b = statistics.median(A), statistics.median(B)
    if b > 1.02 * a + 10: over.append("%s %.0f vs %.0f" % (k, b, a))
    print("  ux2 first valid %s: B %.0f vs A %.0f ms" % (k, b, a))
for (a, r), v in sorted(U.items()):
    pr, en = {}, {}
    for x in lines(os.path.join(q, "reqlog_%s_%d.jsonl" % (a, r))):
        if x.get("event") == "request_prompt": pr[x["request_id"]] = x["data"]
        if x.get("event") == "request_end": en[x["request_id"]] = x["data"]
    for x in v:
        if x["req"] in ("cold", "tool", "followup", "rewrite"):
            p, e = pr.get(x["id"]) or {}, en.get(x["id"]) or {}
            print("  where %s%d %-8s valid %6.0f prompt %6.1f begin %6.1f prefill %7.1f first %7.1f reuse %s" % (a, r, x["req"], x["first_valid_ms"] or 0, p.get("prompt_ms") or -1, e.get("begin_ms") or -1, e.get("prefill_ms") or -1, e.get("first_ms") or -1, e.get("reuse")))
print("HW4", "PASS" if ok4 and not over else "FAIL", "start to health s %s; ux2 over: %s" % ({"%s%d" % k: round(v, 1) for k, v in sorted(st.items())}, over or "none"))
PY
python3 -IB - "$Q/verdict.txt" >> "$Q/verdict.txt" <<'PY'
import sys
v = [l for l in open(sys.argv[1]) if l[:3] in ("HW1", "HW2", "HW3", "HW4")]
print("PLE_WARM", "PASS" if len(v) == 4 and all(l.split()[1] == "PASS" for l in v) else "FAIL")
PY
log "verdict: $(grep -E '^(HW|PLE)' "$Q/verdict.txt" | tr '\n' '|' | cut -c1-1200)"
log "HUX19B_DONE"
