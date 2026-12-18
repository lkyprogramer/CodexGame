#!/usr/bin/env bash
# LQ-R03 LS2 smoke (v3.0.411, exploration only, no verdict): where serve --loop --passes 1 parts from the trunk (CLI greedy is equal
# under every env step, LT2). Binary fork 26 (LS build, no rebuild). Each arm answers the first 2 agentic items greedily (chat, 256 tokens)
# and sampled with the author's seeds (lq_r03_suite.py --limit 2): b (trunk, E), t1 (--loop --passes 1, E), b_ng (trunk, ASTRAL_Q4_GRAPH=0),
# b_sa0 / t1_sa0 (ASTRAL_Q4_SCRATCH_ALIAS=0). Texts compared with t1 / t1_sa0.
# usage (from $LAB): (setsid bash scratch/q4_lqs2_smoke.sh <package commit> <F commit, full> <bundle, absolute> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/lqs2_smoke"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}; BU=${3:?bundle}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; LQ="$LAB/dl_lq_v22"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
OV="$MODELS/qwen4/swift-attn-overlay@b4be5d4"; HF="$LAB/scratch/humanevalpack_python_test.jsonl"; SU="$LAB/scratch/lq_r03_suite.py"
cd "$LAB" || exit 1
[ -s "$LQ/ckpt_best.safetensors" ] && [ -d "$OV" ] && [ -s "$SU" ] || { log "missing adapter, overlay or suite"; exit 1; }
log "package $PC; F $FC"
[ -x "$F" ] || { log "no binary $F"; exit 1; }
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
E="$H18 ASTRAL_Q4_ARENA=1 ASTRAL_Q4_PF_NL0=1 ASTRAL_Q4_OVERLAY=$OV ASTRAL_GDN_R8U=5 ASTRAL_Q4_HC_MIX64=1 ASTRAL_Q4_GPU_SAMPLE=1"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" "$OV"/* > /dev/null 2>&1; log "page cache: read in $(( $(date +%s) - t0 )) s"
g before
arm() {  # name, extra env, serve words after --no-draft...
  local a=$1 xe=$2 used SP up; shift 2
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$a rc=98: GPU busy ($used MiB used)"; return; }
  env $E $xe "$F" serve-qwen4 "$M" --no-draft --ctx 32768 --tmax 4096 --port 8794 "$@" > "$Q/serve_$a.log" 2>&1 &
  SP=$!
  up=1; for _ in $(seq 1 900); do curl -sf localhost:8794/health > /dev/null && { up=0; break; }; kill -0 $SP 2>/dev/null || break; sleep 1; done
  if [ $up = 0 ]; then
    python3 -I - "$SU" "$Q/greedy_$a.json" > "$Q/greedy_$a.log" 2>&1 <<'PY'
import importlib.util, json, sys
spec = importlib.util.spec_from_file_location("s", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
out = {}
for it in m.build_stateful_agent_bench()[:2]:
    r = m.post("http://localhost:8794", "/v1/chat/completions", {"messages": [{"role": "user", "content": it["prompt"]}], "reasoning_effort": "xhigh", "temperature": 0, "max_tokens": 256})
    out[it["id"]] = r["choices"][0]["message"].get("reasoning_content") or ""
json.dump(out, open(sys.argv[2], "w"))
PY
    log "$a greedy rc=$?"
    timeout 3600 python3 -I "$SU" run http://localhost:8794 "$a" "$Q/roll_$a.jsonl" --hefix "$HF" --suites agentic_state_planner --limit 2 --effort xhigh > "$Q/run_$a.log" 2>&1
    log "$a sampled rc=$?: $(tail -1 "$Q/run_$a.log" | cut -c1-200)"
  else log "$a: server did not come up: $(tail -2 "$Q/serve_$a.log" | tr '\n' ' ' | cut -c1-260)"; fi
  kill $SP 2>/dev/null; wait $SP 2>/dev/null
  g "$a"
}
arm b ""
arm t1 "" --loop "$LQ" --passes 1
arm b_ng "ASTRAL_Q4_GRAPH=0"
arm b_sa0 "ASTRAL_Q4_SCRATCH_ALIAS=0"
arm t1_sa0 "ASTRAL_Q4_SCRATCH_ALIAS=0" --loop "$LQ" --passes 1
g after
python3 -IB - "$Q" > "$Q/cmp.txt" 2>&1 <<'PY'
import json, os, sys
q = sys.argv[1]
def g(a):
    try: return json.load(open(os.path.join(q, "greedy_%s.json" % a)))
    except (OSError, ValueError): return None
def s(a):
    try: return {r["id"]: r["text"] for r in map(json.loads, open(os.path.join(q, "roll_%s.jsonl" % a)))}
    except OSError: return None
for ref in ("t1", "t1_sa0"):
    for a in ("b", "b_ng", "b_sa0", "t1", "t1_sa0"):
        if a == ref: continue
        x, y = g(a), g(ref); u, v = s(a), s(ref)
        if x is None or y is None or u is None or v is None: print(a, "vs", ref, "MISSING"); continue
        print("%-7s vs %-7s greedy %s sampled %s" % (a, ref, ["EQUAL" if x[k] == y[k] else "DIFF" for k in sorted(y)], ["EQUAL" if u[k] == v[k] else "DIFF" for k in sorted(v)]))
PY
log "LQS2_DONE"
