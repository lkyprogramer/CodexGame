#!/usr/bin/env bash
# LQ-R03 LS smoke (v3.0.410, exploration only, no verdict): serve-qwen4 --loop (fork 26) before the LQ-R03 contract.
# Builds fork $2 (precheck first). Kernel env = the v3.0.406 deployment kernel env (H18 + ARENA + PF_NL0 + Swift overlay + GDN_R8U=5 +
# HC_MIX64) + GPU_SAMPLE, every arm --no-draft and without REUSE, --ctx 32768 --tmax 4096. Arms: b (trunk), t1 (--loop v2.2 --passes 1),
# t3 (--passes 3), lo (trunk, reasoning_effort low). lq_r03_suite.py runs the first 4 agentic_state_planner items (sampled, the
# author's seeds) per arm, the first 2 for lo. Expectations (not gates): t1 texts equal b's (T=1 is the trunk bit for bit, LQ-V22a);
# t3 answers parse; ms per token and peak memory per arm.
# usage (from $LAB): (setsid bash scratch/q4_lqs_smoke.sh <package commit> <F commit, full> <bundle, absolute> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/lqs_smoke"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}; BU=${3:?bundle}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; LQ="$LAB/dl_lq_v22"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
OV="$MODELS/qwen4/swift-attn-overlay@b4be5d4"; HF="$LAB/scratch/humanevalpack_python_test.jsonl"; SU="$LAB/scratch/lq_r03_suite.py"
cd "$LAB" || exit 1
[ -s "$LQ/ckpt_best.safetensors" ] && [ -d "$OV" ] && [ -s "$SU" ] || { log "missing adapter, overlay or suite"; exit 1; }
log "package $PC; F $FC; starting"
git -C src/astral fetch -q "$BU" +q4-m0:refs/heads/q4-m0; sleep 2
bash scratch/q4_precheck.sh "$BU" "$FC" "$Q/precheck" > "$Q/precheck.out" 2>&1
log "precheck rc=$?: $(grep -E '^(fmt|clippy|diag)' "$Q/precheck/precheck.txt" 2>/dev/null | tr '\n' ' ')"
bash scratch/safe_io.sh || { log "timing phase: not building"; exit 1; }
B() { CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" \
      CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" nice -n 19 "$@"; }
( cd src/q4m0 && [ "$(git rev-parse HEAD)" = "$FC" ] && B cargo build --release -j 2 -p astral-cli > "$Q/build.log" 2>&1 \
    && cp -p "$LAB/build/q4m0-target/release/astral" "$F" ) || { log "build failed (build.log)"; exit 1; }
log "built $(sha256sum "$F" | cut -c1-16)"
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
arm() {  # name, effort, limit, serve words after --no-draft...
  local a=$1 eff=$2 lim=$3 used SP MP up; shift 3
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$a rc=98: GPU busy ($used MiB used)"; return; }
  env $E "$F" serve-qwen4 "$M" --no-draft --ctx 32768 --tmax 4096 --port 8794 "$@" > "$Q/serve_$a.log" 2>&1 &
  SP=$!
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 500 > "$Q/mem_$a.txt" 2>/dev/null &
  MP=$!
  up=1; for _ in $(seq 1 900); do curl -sf localhost:8794/health > /dev/null && { up=0; break; }; kill -0 $SP 2>/dev/null || break; sleep 1; done
  if [ $up = 0 ]; then
    log "$a up: $(grep -E 'loaded|looped' "$Q/serve_$a.log" | tr '\n' ' ' | cut -c1-260)"
    timeout 3600 python3 -I "$SU" run http://localhost:8794 "$a" "$Q/roll_$a.jsonl" --hefix "$HF" --suites agentic_state_planner --limit "$lim" --effort "$eff" > "$Q/run_$a.log" 2>&1
    log "$a run rc=$?: $(tail -1 "$Q/run_$a.log" | cut -c1-200)"
  else log "$a: server did not come up: $(tail -2 "$Q/serve_$a.log" | tr '\n' ' ' | cut -c1-260)"; fi
  kill $SP 2>/dev/null; wait $SP 2>/dev/null; kill $MP 2>/dev/null; wait $MP 2>/dev/null
  log "$a peak used $(sort -n "$Q/mem_$a.txt" | tail -1) MiB"
  g "$a"
}
arm b xhigh 4
arm t1 xhigh 4 --loop "$LQ" --passes 1
arm t3 xhigh 4 --loop "$LQ" --passes 3
arm lo low 2
g after
python3 -IB "$SU" stats "$Q" --base b > "$Q/stats.txt" 2>&1
python3 -IB - "$Q" >> "$Q/stats.txt" 2>&1 <<'PY'
import json, os, sys
q = sys.argv[1]
def ld(a):
    try: return {(r["suite"], r["id"]): r for r in map(json.loads, open(os.path.join(q, "roll_%s.jsonl" % a)))}
    except OSError: return {}
b, t1, t3 = ld("b"), ld("t1"), ld("t3")
print("t1 vs b texts:", {k[1]: ("EQUAL" if t1.get(k, {}).get("text") == v["text"] else "DIFF") for k, v in b.items()})
for a, d in (("b", b), ("t1", t1), ("t3", t3)):
    toks = sum(r["completion_tokens"] for r in d.values()); ms = sum(r["wall_ms"] for r in d.values())
    if toks: print("%s: %d tokens in %.0f ms, %.2f ms/token" % (a, toks, ms, ms / toks))
PY
log "LQS_DONE"
