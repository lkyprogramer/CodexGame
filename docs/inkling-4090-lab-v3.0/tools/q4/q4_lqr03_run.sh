#!/usr/bin/env bash
# LQ-R03 capability baseline, part 1 (v3.0.412; contract frozen before the run, docs/07_tasks.md v3.0.412). v2.2 adapter on serve-qwen4 (fork 26,
# binary astral-q4-5427a1e3), kernel env E = the v3.0.406 deployment kernel env + GPU_SAMPLE, --no-draft, no REUSE, --ctx 32768 --tmax 4096.
# Suites (lq_r03_suite.py, items fixed: agentic e7e32825..., humanevalfix c5df7ede...): agentic_state_planner 80, humanevalfix_think 164;
# the author's sampling and think-budget rule; 3 reps (seed 42 + rep * 10000 + i).
# Arms: stock (trunk, xhigh), lo (trunk, low), t2 (--loop v2.2 --passes 2), t3 (--passes 3). I0 first: t1 (--passes 1) on the first 8
# items of each suite, rep 0, must give stock's texts, else BLOCKED. Rep order: 0 stock lo t2 t3, 1 t3 t2 lo stock, 2 stock lo t2 t3.
# Resumable: an arm's jsonl is appended and done (suite, item, rep) are skipped. The verdict is lq_r03_suite.py stats plus the
# contract's H1 / H2 reading (07_tasks.md), written to stats.txt; the run itself decides nothing.
# usage (from $LAB): (setsid bash scratch/q4_lqr03_run.sh <package commit> <F commit, full> <bundle, absolute> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/lqr03_run"; mkdir -p "$Q"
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
[ "$(sha256sum "$F" | cut -c1-16)" = 7729dabf844f9f08 ] || { log "binary sha256 differs"; exit 1; }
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
arm() {  # name, effort, limit (0: all), reps, serve words after --no-draft...
  local a=$1 eff=$2 lim=$3 reps=$4 used SP MP up; shift 4
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$a rc=98: GPU busy ($used MiB used)"; return; }
  env $E "$F" serve-qwen4 "$M" --no-draft --ctx 32768 --tmax 4096 --port 8794 "$@" > "$Q/serve_$a.log" 2>&1 &
  SP=$!
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 500 > "$Q/mem_$a.txt" 2>/dev/null &
  MP=$!
  up=1; for _ in $(seq 1 900); do curl -sf localhost:8794/health > /dev/null && { up=0; break; }; kill -0 $SP 2>/dev/null || break; sleep 1; done
  if [ $up = 0 ]; then
    log "$a up: $(grep -E 'loaded|looped' "$Q/serve_$a.log" | tr '\n' ' ' | cut -c1-260)"
    timeout 28800 python3 -I "$SU" run http://localhost:8794 "$a" "$Q/roll_$a.jsonl" --hefix "$HF" --suites agentic_state_planner,humanevalfix_think --limit "$lim" --reps "$reps" --effort "$eff" >> "$Q/run_$a.log" 2>&1
    log "$a run rc=$?: $(tail -1 "$Q/run_$a.log" | cut -c1-200)"
  else log "$a: server did not come up: $(tail -2 "$Q/serve_$a.log" | tr '\n' ' ' | cut -c1-260)"; fi
  kill $SP 2>/dev/null; wait $SP 2>/dev/null; kill $MP 2>/dev/null; wait $MP 2>/dev/null
  log "$a peak used $(sort -n "$Q/mem_$a.txt" | tail -1) MiB"
  g "$a"
}
python3 -I "$SU" items --hefix "$HF" > "$Q/items.txt"
grep -q e7e32825d1417eb0 "$Q/items.txt" && grep -q c5df7ede18fd281e "$Q/items.txt" || { log "item hashes differ: $(tr '\n' ' ' < "$Q/items.txt")"; exit 1; }
if [ ! -s "$Q/I0_PASS" ]; then
  arm stock xhigh 8 1
  arm t1 xhigh 8 1 --loop "$LQ" --passes 1
  python3 -IB - "$Q" > "$Q/I0.txt" 2>&1 <<'PY'
import json, os, sys
q = sys.argv[1]
ld = lambda a: {(r["suite"], r["id"], r["rep"]): r["text"] for r in map(json.loads, open(os.path.join(q, "roll_%s.jsonl" % a)))}
b, t = ld("stock"), ld("t1")
keys = sorted(t)
bad = [k for k in keys if b.get(k) != t[k]]
print("I0 %d pairs, differing %s" % (len(keys), bad))
print("PASS" if len(keys) == 16 and not bad else "FAIL")
PY
  if [ "$(tail -1 "$Q/I0.txt")" = PASS ]; then echo pass > "$Q/I0_PASS"; log "I0 PASS"; else log "I0 FAIL: $(head -1 "$Q/I0.txt" | cut -c1-200); BLOCKED"; exit 1; fi
fi
for spec in "stock xhigh 1" "lo low 1" "t2 xhigh 1" "t3 xhigh 1" "t3 xhigh 2" "t2 xhigh 2" "lo low 2" "stock xhigh 2" "stock xhigh 3" "lo low 3" "t2 xhigh 3" "t3 xhigh 3"; do
  set -- $spec
  case $1 in t2) w="--loop $LQ --passes 2" ;; t3) w="--loop $LQ --passes 3" ;; *) w="" ;; esac
  arm "$1" "$2" 0 "$3" $w
done
g after
python3 -I "$SU" stats "$Q" --base stock > "$Q/stats.txt" 2>&1
log "LQR03_DONE"
