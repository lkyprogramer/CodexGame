#!/usr/bin/env bash
# Q4-21 HX27 (v3.0.395): ASTRAL_Q4_DFEED_LAST=1 (fork 23). DG probe (v3.0.394): the draft costs about 270 ms of the 200K cold
# server prefill (D 16,937 vs --no-draft 16,668 ms), mostly the DFEED_TAIL feeds before each of the 25 marks. T feeds the
# draft only before the last mark (the end mark) and the end; a request resuming from an earlier mark finds a stale draft
# window (acceptance only: the verify keeps the output exact).
# Same binary F (fork 23) for both arms:
#   A  the deployment (v3.0.391)      T  A + ASTRAL_Q4_DFEED_LAST=1
# Rounds A1 T1 T2 A2 A3 T3: q4_http_ux2.py think 32768 and 204800 (--grow 4, --answer-tokens 4096) and greedy 32768 (--grow 4);
# round 1 of each arm also runs q4_task_panel_h.py --suite lret-6 (120K / 190K retrieval, greedy + think seeds 1-8).
# Decided before the run:
#   HT1 every ux2 request 200 with its checks passed, the same number of records per round; 54 panel records per arm, no errors;
#   HT2 think 204800 cold first valid output (median of the rounds): T <= A - 100 ms;
#   HT3 first valid output (median of the rounds; also total on the greedy panel, whose output is the same) T <= 1.02 x A +
#       10 ms for cold / tool / followup / grow_rewrite / rewrite on each panel and length;
#   HT4 lret panel: think T >= A - 4 (of 48), greedy T >= A - 1 (of 6); lret think wall T <= 1.03 x A.
#   T deploys on HT1-HT4.
# usage (from $LAB): (setsid bash scratch/q4_hux27_gate.sh <package commit> <fork commit, full> <bundle, absolute> <overlay: keep|drop> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/hux27_gate"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?fork commit}; BU=${3:?bundle}; OVK=${4:?keep or drop}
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
log "cargo test astral-api rc=$trc: $(grep -E '^test result' "$Q/test_api.log" | tail -1); $(grep -E '^(par_pieces_keep_real_ids|prefix_reuse_keeps_real_ids)' "$Q/test_api.log" | tr '\n' ' ')"
[ $trc = 0 ] && grep -q '^par_pieces_keep_real_ids: [0-9]* ids equal' "$Q/test_api.log" && grep -q '^prefix_reuse_keeps_real_ids: [0-9]* ids equal, 4 reused' "$Q/test_api.log" && grep -q 'end_point_is_the_last_launch_boundary_before_the_ask ... ok' "$Q/test_api.log" || { log "test failed or skipped: not timing"; exit 1; }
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
OV="$MODELS/qwen4/swift-attn-overlay@b4be5d4"
[ -s "$OV/MANIFEST.json" ] || { log "no overlay"; exit 1; }
armenv() {
  local e="$H18 $SD ASTRAL_Q4_REUSE=1 ASTRAL_Q4_REUSE_CK=8192 ASTRAL_Q4_TOK_CACHE=1 ASTRAL_Q4_DFEED_TAIL=1 ASTRAL_Q4_TOK_PAR=1 ASTRAL_Q4_REUSE_TAIL=2 ASTRAL_Q4_GPU_SAMPLE=1 ASTRAL_Q4_SPEC_SAMPLE=1 ASTRAL_Q4_PLE_WARM=1 ASTRAL_Q4_TOK_PAR_MIN=16384 ASTRAL_Q4_TOK_PREFIX=1 ASTRAL_Q4_REUSE_END=256 ASTRAL_Q4_PF_NL0=1 ASTRAL_Q4_REUSE_END_IN=1 ASTRAL_Q4_REUSE_END_IN_MIN=65536"
  [ "$OVK" = keep ] && e="$e ASTRAL_Q4_OVERLAY=$OV"
  case $1 in A) echo "$e" ;; T) echo "$e ASTRAL_Q4_DFEED_LAST=1" ;; esac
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
      timeout 3600 python3 -IB scratch/q4_http_ux2.py http://localhost:8794 "$CORPUS" $n "hx27-t-r$r-$n" "$Q/ux_${a}_$r.jsonl" --think --grow 4 --answer-tokens 4096 >> "$Q/ux.err" 2>&1
      log "$a r$r think $n rc=$?"
    done
    timeout 1800 python3 -IB scratch/q4_http_ux2.py http://localhost:8794 "$CORPUS" 32768 "hx27-g-r$r" "$Q/ux_${a}_$r.jsonl" --grow 4 >> "$Q/ux.err" 2>&1
    log "$a r$r greedy 32768 rc=$?"
    if [ $r = 1 ]; then
      timeout 7200 python3 -IB scratch/q4_task_panel_h.py http://localhost:8794 "$CORPUS" $a "$Q/lret_$a.jsonl" --suite lret-6 --seeds 8 --max-tokens 16384 > "$Q/lret_$a.out" 2>&1
      log "$a lret panel rc=$?: $(tail -1 "$Q/lret_$a.out" | cut -c1-160)"
    fi
  else log "$a r$r: server did not come up: $(tail -2 "$Q/serve_${a}_$r.log" | tr '\n' ' ')"; fi
  kill $SP 2>/dev/null; wait $SP 2>/dev/null
  g "${a}_$r"
}
g before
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
ht2 = {}
for k in (("think", 204800, "cold"),):
    A, T = fv.get(("A",) + k), fv.get(("T",) + k)
    ht2[k] = (statistics.median(T), statistics.median(A)) if A and T else None
ok2 = all(v is not None and v[0] <= v[1] - 100 for v in ht2.values())
print("HT2", "PASS" if ok2 else "FAIL", "cold first valid T vs A: %s" % {"%s %d" % k[:2]: (None if v is None else "%.0f vs %.0f" % v) for k, v in ht2.items()})
print("HT3", "PASS" if not over else "FAIL", "over: %s" % (over or "none"))
L = {a: lines(os.path.join(q, "lret_%s.jsonl" % a)) for a in "AT"}
lerr = [(a, y["item"], y["seed"]) for a in L for y in L[a] if (y["why"] or "").startswith("error")]
def lp(a, tr): return sum(y["pass"] for y in L[a] if y["track"] == tr)
lt, la, gt, ga = lp("T", "think"), lp("A", "think"), lp("T", "greedy"), lp("A", "greedy")
def lw(a): return sum(y.get("total_ms") or 0 for y in L[a] if y["track"] == "think") / 1e3
ok4 = all(len(L[a]) == 54 for a in L) and not lerr and lt >= la - 4 and gt >= ga - 1 and lw("T") <= 1.03 * lw("A")
print("  lret think wall T %.0f s vs A %.0f s" % (lw("T"), lw("A")))
print("HT4", "PASS" if ok4 else "FAIL", "lret think T %d vs A %d of 48; greedy T %d vs A %d of 6; records %s; errors %s" % (lt, la, gt, ga, {a: len(L[a]) for a in L}, lerr[:6]))
for a in "AT":
    print("  %s lret failures: %s" % (a, sorted((y["item"], str(y["seed"]) if y["seed"] is not None else "g", (y["why"] or "")[:30]) for y in L[a] if not y["pass"])))
diff = []
print("DFEED_LAST", "DEPLOY" if ok1 and ok2 and not over and ok4 else "HOLD")
PY
log "verdict: $(grep -E '^(HT|REUSE)' "$Q/verdict.txt" | tr '\n' '|' | cut -c1-1500)"
log "HX27_DONE"
