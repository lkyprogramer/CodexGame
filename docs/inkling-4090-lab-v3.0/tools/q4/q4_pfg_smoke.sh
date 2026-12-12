#!/usr/bin/env bash
# Q4-21 PFG smoke (v3.0.350): where the deployment's 204,800 cold server prefill (18.45 s, HX7) spends its second over the CLI's
# plain prefill (17.49 s, P14 G9), and why the first server of a run was about 1 s slower (HX6, HX7 A r1). Not a gate: attribution only.
# Servers in order on F = astral-q4-<fork commit>, each: one short warm-up, 10 s idle, then q4_http_ux.py at 204,800 twice (two tags:
# two cold requests). D1 the deployment; N D without REUSE_CK; P D without the draft (no --draft); a 120 s idle; D2 the deployment again.
# Read: receipts' prefill_ms of the cold requests (D - N: marks; D - P: draft taps and tail feed; D1 vs D2 and first vs second cold:
# order and idle effects); GPU clocks sampled every 200 ms beside the memory (read-only query).
# usage (from $LAB): (setsid bash scratch/q4_pfg_smoke.sh <package commit> <fork commit, full> <bundle, absolute> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/pfg_smoke"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?fork commit}; BU=${3:?bundle}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; F0="$LAB/runs/q4/bin/astral-q4-73b7a746"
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
( cd src/q4m0 && B cargo test --release -j 2 -p astral-api qwen4chat > "$Q/test_api.log" 2>&1 ); log "cargo test astral-api qwen4chat rc=$?: $(grep -E '^test result' "$Q/test_api.log" | tail -1)"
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
DEP="$H18 $SD ASTRAL_Q4_REUSE=1 ASTRAL_Q4_REUSE_CK=8192 ASTRAL_Q4_TOK_CACHE=1 ASTRAL_Q4_DFEED_TAIL=1"
armenv() { case $1 in D1|D2|P) echo "$DEP" ;; N) echo "$DEP" | sed 's/ ASTRAL_Q4_REUSE_CK=8192//' ;; esac; }
draftarg() { case $1 in P) ;; *) echo "--draft $D" ;; esac; }
binof() { echo "$F"; }
arm() {  # arm, round
  local a=$1 r=$2 S SP up used
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$a $r: GPU busy ($used MiB used)"; return; }
  nvidia-smi --query-gpu=memory.used,clocks.sm,clocks.mem,power.draw,temperature.gpu --format=csv,noheader,nounits -lms 200 > "$Q/mem_${a}_$r" 2>/dev/null &
  S=$!
  env $(armenv $a) ASTRAL_REQUEST_LOG="$Q/reqlog_${a}_$r.jsonl" "$(binof $a)" serve-qwen4 "$M" $(draftarg $a) --ctx 206848 --tmax 4096 --port 8794 \
      > "$Q/serve_${a}_$r.log" 2>&1 &
  SP=$!
  up=1; for _ in $(seq 1 200); do curl -sf localhost:8794/health > /dev/null && { up=0; break; }; kill -0 $SP 2>/dev/null || break; sleep 2; done
  if [ $up = 0 ]; then
    curl -sf -m 120 localhost:8794/v1/chat/completions -H 'Content-Type: application/json' \
      -d '{"model":"qwen4","messages":[{"role":"user","content":"Say hello."}],"max_tokens":8,"temperature":0,"reasoning_effort":"off"}' > /dev/null
    sleep 10
    for t in 1 2; do
      timeout 1800 python3 -IB scratch/q4_http_ux.py http://localhost:8794 "$CORPUS" 204800 "pfg-$a-$t" "$Q/ux_${a}_$r.jsonl" >> "$Q/ux.err" 2>&1
      log "$a t$t rc=$?"
    done
  else log "$a r$r: server did not come up: $(tail -2 "$Q/serve_${a}_$r.log" | tr '\n' ' ')"; fi
  kill $SP 2>/dev/null; wait $SP 2>/dev/null; kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$a peak $(cut -d, -f1 "$Q/mem_${a}_$r" | sort -n | tail -1) MiB"
  g "${a}_$r"
}
g before
arm D1 1; arm N 1; arm P 1
log "idle 120 s"; sleep 120
arm D2 1
g after
python3 -IB - "$Q" > "$Q/summary.txt" 2>&1 <<'PY'
import json, os, sys
q = sys.argv[1]
for a in ("D1", "N", "P", "D2"):
    p = os.path.join(q, "reqlog_%s_1.jsonl" % a)
    try: ev = [json.loads(l) for l in open(p) if l.strip()]
    except OSError: print(a, "no receipts"); continue
    rows = [e["data"] for e in ev if e.get("event") == "request_end" and (e["data"].get("prompt_tokens") or 0) > 200000]
    cold = ["%.0f" % d["prefill_ms"] for d in rows if d.get("reuse") == "cold"]
    other = ["%s %d %.0f" % (d.get("reuse"), d.get("reused_tokens") or 0, d["prefill_ms"]) for d in rows if d.get("reuse") != "cold"]
    m = os.path.join(q, "mem_%s_1" % a)
    sm = sorted(int(float(l.split(",")[1])) for l in open(m) if l.count(",") >= 4 and l.split(",")[1].strip().replace(".", "").isdigit()) if os.path.exists(m) else []
    print(a, "cold prefill_ms", cold, "| others", other, "| sm clock MHz min/median/max", (sm[0], sm[len(sm) // 2], sm[-1]) if sm else None)
PY
log "summary: $(tr '\n' '|' < "$Q/summary.txt")"
log PFG_DONE
