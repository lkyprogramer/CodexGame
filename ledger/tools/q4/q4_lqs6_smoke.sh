#!/usr/bin/env bash
# LQ-R03 LS6 smoke (v3.0.411, exploration only, no verdict): LS5 shows the restart nondeterminism without graphs too. Per serve start (E, three
# starts): /tokenize ids of agentic item 0 (saved), then /v1/completions greedy on those ids (64 tokens) and on the ids of start 1 (fixed
# ids). CLI: qwen4-spec none --n 64 on the start-1 ids, twice. Separates the prompt rendering from the engine.
# usage (from $LAB): (setsid bash scratch/q4_lqs6_smoke.sh <package commit> <F commit, full> <bundle, absolute> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/lqs6_smoke"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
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
arm() {  # name, env
  local a=$1 ee=$2 used SP up
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$a rc=98: GPU busy ($used MiB used)"; return; }
  env $ee "$F" serve-qwen4 "$M" --no-draft --ctx 32768 --tmax 4096 --port 8794 > "$Q/serve_$a.log" 2>&1 &
  SP=$!
  up=1; for _ in $(seq 1 900); do curl -sf localhost:8794/health > /dev/null && { up=0; break; }; kill -0 $SP 2>/dev/null || break; sleep 1; done
  if [ $up = 0 ]; then
    python3 -I - "$SU" "$Q" "$a" > "$Q/greedy_$a.log" 2>&1 <<'PY'
import importlib.util, json, os, sys
spec = importlib.util.spec_from_file_location("s", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
q, a = sys.argv[2], sys.argv[3]
u = "http://localhost:8794"
it = m.build_stateful_agent_bench()[0]
ids = m.post(u, "/tokenize", {"messages": [{"role": "user", "content": it["prompt"]}], "reasoning_effort": "xhigh"})["tokens"]
json.dump(ids, open(os.path.join(q, "ids_%s.json" % a), "w"))
f1 = os.path.join(q, "ids_E_1.json")
fixed = json.load(open(f1)) if os.path.exists(f1) else ids
own = m.post(u, "/v1/completions", {"prompt": ids, "temperature": 0, "max_tokens": 64})["choices"][0]["text"]
fx = m.post(u, "/v1/completions", {"prompt": fixed, "temperature": 0, "max_tokens": 64})["choices"][0]["text"]
json.dump({"own": own, "fixed": fx}, open(os.path.join(q, "greedy_%s.json" % a), "w"))
open(os.path.join(q, "ids_E_1.txt"), "w").write(" ".join(map(str, fixed)))
PY
    log "$a greedy rc=$?"
  else log "$a: server did not come up: $(tail -2 "$Q/serve_$a.log" | tr '\n' ' ' | cut -c1-260)"; fi
  kill $SP 2>/dev/null; wait $SP 2>/dev/null
  g "$a"
}
for k in 1 2 3; do arm "E_$k" "$E"; done
for k in 1 2; do
  env $E timeout 1800 "$F" qwen4-spec "$M" none "$Q/C_$k" --n 64 --capacity 32768 --tmax 4096 @"$Q/ids_E_1.txt" > "$Q/C_$k.log" 2>&1
  log "C_$k rc=$?: $(grep -E '^qwen4-spec|rror' "$Q/C_$k.log" | tail -1 | cut -c1-160)"; g "C_$k"
done
g after
python3 -IB - "$Q" > "$Q/cmp.txt" 2>&1 <<'PY'
import json, os, sys
q = sys.argv[1]
ld = lambda f: json.load(open(os.path.join(q, f)))
ids = [ld("ids_E_%d.json" % k) for k in (1, 2, 3)]
print("prompt ids across starts:", ["EQUAL" if x == ids[0] else "DIFF (len %d vs %d)" % (len(x), len(ids[0])) for x in ids[1:]])
g = [ld("greedy_E_%d.json" % k) for k in (1, 2, 3)]
print("own-ids greedy text, distinct across starts:", len({x["own"] for x in g}))
print("fixed-ids greedy text, distinct across starts:", len({x["fixed"] for x in g}))
c = [ld("C_%d.json" % k)["plain"] for k in (1, 2)]
print("CLI plain tokens run 1 vs 2:", "EQUAL" if c[0]["tokens"] == c[1]["tokens"] else "DIFF", "prefill hash", "SAME" if c[0]["prefill_hash"] == c[1]["prefill_hash"] else "DIFF")
PY
log "LQS6_DONE"
