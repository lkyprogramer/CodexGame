#!/usr/bin/env bash
# Q1 (v3.0.450): the looped trunk (Looped-Qwen4 v2.2 adapter) against stock on the calibrated evalset, plan section 5.
# Contract frozen before the run (docs/07_tasks.md, v3.0.450). Production is stopped (user, 2026-12-15) and stays stopped.
# Items (q1_cells.py on the Q0b calibration): per setting, for F1.perm, F1.reg, F2, F3 the calibrated depths at 30-70% (at most
# two; else the closest to 50%), held-out seeds 100000-100024, plus NEG at the same seeds.
#   nothink  reasoning off, temperature 0.7 / top_p 0.8, max_tokens 4096
#   low      reasoning_effort low, temperature 1.0 / top_p 0.95, max_tokens 16384
#   direct   capability diagnostics (q1_cells.py: every cell of F1.perm, F1.reg, F3 and the F2c chain / last / indep variants,
#            seeds 100000-100049): reasoning off, temperature 0, answer-only instruction, max_tokens 96; S, T2, T3 once each
# Arms, binary F, one server each:
#   S   the production kernel environment without draft / reuse / park words and without PF_F16S (Q0c: I0 28/28), --no-draft,
#       ctx 32768: reps 0, 1, 2 in both settings
#   T2  S + --loop v2.2 --passes 2: reps 0, 1;  T3  --passes 3: reps 0, 1
#   P   the production run.sh environment with the draft (ctx 206848): the escalation controls, rep 0: the nothink items at
#       reasoning_effort low, the low items at xhigh (max_tokens 16384)
# I0 again first: L1 (--passes 1) on the first 12 nothink items, rep 0, must equal S's replies, else BLOCKED.
# Two phases (v3.0.450, after the review of the GPT Q-phase memo and its sources): phase 1 runs direct and nothink for S, T2,
# T3 and P's nothink escalation; q1_stats.py --futility then decides (rule frozen in its docstring) whether phase 2 (the low
# setting, about 10 GPU hours) runs. Stopping for futility only cannot raise the chance of a false SIGNAL.
# The verdict is q1_stats.py (rules in its docstring); the run itself decides nothing.
# usage (from $LAB): (setsid bash scratch/q4_q1.sh <package commit> <binary name> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/q1"; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; F="$LAB/runs/q4/bin/${2:?binary}"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
LQ="$LAB/dl_lq_v22"; PROD=openclaw-qwen38-next.service; EV="$LAB/scratch/evalset"
cd "$LAB" || exit 1
[ -x "$F" ] && [ -s "$LQ/ckpt_best.safetensors" ] || { log "missing binary or adapter"; exit 1; }
for _ in $(seq 1 720); do grep -q -E "Q0B_DONE|guard rc=3" runs/q4/q0b/STATUS 2>/dev/null && break; sleep 30; done
grep -q Q0B_DONE runs/q4/q0b/STATUS || { log "no Q0b calibration"; exit 1; }
cp "$LAB/scratch/vocab_freq64k.txt" "$Q/" || exit 1
if [ ! -s "$Q/cells.txt" ]; then python3 -IB "$EV/q1_cells.py" runs/q4/q0b "$Q" > /dev/null 2>&1 || { log "cell build failed"; exit 1; }; fi
head -12 "$Q/items_nothink.jsonl" > "$Q/items_i0.jsonl"
log "package $PC; F $(sha256sum "$F" | cut -c1-16); $(grep -E '^(nothink|low):' "$Q/cells.txt" | tr '\n' ' '); prod $(systemctl is-active "$PROD")"
[ "$(systemctl is-active "$PROD")" = active ] && { log "production is running: not touching it"; exit 1; }
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" "$D"/*.safetensors "$LQ"/* > /dev/null; log "page cache: read in $(( $(date +%s) - t0 )) s"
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
armenv() {
  local e="$H18 $SD ASTRAL_Q4_REUSE=1 ASTRAL_Q4_REUSE_CK=8192 ASTRAL_Q4_TOK_CACHE=1 ASTRAL_Q4_DFEED_TAIL=1 ASTRAL_Q4_TOK_PAR=1 ASTRAL_Q4_REUSE_TAIL=2 ASTRAL_Q4_GPU_SAMPLE=1 ASTRAL_Q4_SPEC_SAMPLE=1 ASTRAL_Q4_PLE_WARM=1 ASTRAL_Q4_TOK_PAR_MIN=16384 ASTRAL_Q4_TOK_PREFIX=1 ASTRAL_Q4_REUSE_END=256 ASTRAL_Q4_PF_NL0=1 ASTRAL_Q4_REUSE_END_IN=1 ASTRAL_Q4_REUSE_END_IN_MIN=65536 ASTRAL_Q4_DFEED_LAST=1"
  e="$e ASTRAL_Q4_OVERLAY=$OV ASTRAL_GDN_R8U=5 ASTRAL_Q4_HC_MIX64=1 ASTRAL_Q4_PARK=3400 ASTRAL_CLAMP_MAX_TOKENS=1"
  e="$e ASTRAL_Q4_IQ_MRX=1 ASTRAL_Q4_TOPK_SEG=1 ASTRAL_Q4_DRAFT_ATTN2=1 ASTRAL_Q4_DRAFT_VOCAB=$Q/vocab_freq64k.txt ASTRAL_Q4_PAR=1"
  e="$e ASTRAL_Q4_IQ_DQ=1 ASTRAL_Q4_ROUTER_FUSE=2 ASTRAL_Q4_AHEAD_V=16 ASTRAL_Q4_AHEAD_VMAX=3 ASTRAL_Q4_HEAD=hybrid ASTRAL_Q4_PF_F16S=1"
  e="$e ASTRAL_Q4_TOPK5=1 ASTRAL_Q4_DENSE_LOW=gdn,qsa,shared,ple ASTRAL_Q4_DENSE_Q6=1"
  e="$e ASTRAL_Q4_IQ_DQ3=1"
  e="$e ASTRAL_Q4_SNAP_BATCH=1 ASTRAL_Q4_REC_DIRECT=1 ASTRAL_Q4_DENSE_TC_MIN=2 ASTRAL_Q4_HC_MIX_TC=2 ASTRAL_Q4_BF16_TC_MIN=2"
  echo "$e"
}

lenv() { armenv | tr ' ' '\n' | grep -v -E '^ASTRAL_Q4_(REUSE|PARK|DRAFT=|DRAFT_FLOOR|DRAFT_ATTN2|DFEED|SPEC_SAMPLE|PF_F16S)' | tr '\n' ' '; }
run() {  # out name, items, mode words...
  local o=$1 it=$2; shift 2
  nice -n 10 python3 -IB "$EV/evalset_run.py" http://localhost:8794 "$Q/$it" "$Q/$o.jsonl" "$@" > "$Q/$o.txt" 2>&1
  log "$o rc=$?: $(grep -c '"grade": "pass"' "$Q/$o.jsonl") pass of $(wc -l < "$Q/$o.jsonl")"
}
up() {  # arm, env words, serve words... (starts the server; SP is its pid)
  local a=$1 e=$2 used; shift 2
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$a: GPU busy ($used MiB used)"; return 1; }
  env $e "$F" serve-qwen4 "$M" --tmax 4096 --port 8794 "$@" >> "$Q/serve_$a.log" 2>&1 &
  SP=$!
  for _ in $(seq 1 900); do curl -sf localhost:8794/health > /dev/null && { log "$a up"; return 0; }; kill -0 $SP 2>/dev/null || break; sleep 1; done
  log "$a: server did not come up: $(tail -3 "$Q/serve_$a.log" | cut -c1-300 | tr '\n' ' ')"; return 1
}
down() { kill $SP 2>/dev/null; wait $SP 2>/dev/null; g "$1"; }
EL="$(lenv)"
g before
if [ ! -s "$Q/I0_PASS" ]; then
  up S "$EL" --no-draft --ctx 32768 && run i0_S items_i0.jsonl --mode nothink --max-tokens 4096; down S_i0
  up L1 "$EL" --no-draft --ctx 32768 --loop "$LQ" --passes 1 && run i0_L1 items_i0.jsonl --mode nothink --max-tokens 4096; down L1
  python3 -IB - "$Q" > "$Q/I0.txt" 2>&1 <<'PY'
import json, sys
q = sys.argv[1]
ld = lambda a: {r["id"]: r["content_sha"] for r in map(json.loads, open("%s/i0_%s.jsonl" % (q, a)))}
a, b = ld("S"), ld("L1")
bad = [k for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)]
print("I0 %d pairs, differing %s" % (len(b), bad))
print("PASS" if len(b) == 12 and not bad else "FAIL")
PY
  if [ "$(tail -1 "$Q/I0.txt")" = PASS ]; then echo pass > "$Q/I0_PASS"; log "I0 PASS"; else log "I0 FAIL: $(head -1 "$Q/I0.txt" | cut -c1-200); BLOCKED"; exit 1; fi
fi
arm() {  # arm, phase (1: direct + nothink, 2: low), reps, serve words...
  local a=$1 ph=$2 reps=$3 r; shift 3
  up "$a" "$EL" --no-draft --ctx 32768 "$@" || return
  if [ "$ph" = 1 ]; then
    run "direct_${a}_r0" items_direct.jsonl --mode direct --max-tokens 96
    for r in $reps; do run "nothink_${a}_r$r" items_nothink.jsonl --mode nothink --rep $r --max-tokens 4096; done
  else
    for r in $reps; do run "low_${a}_r$r" items_low.jsonl --mode think --effort low --rep $r --max-tokens 16384; done
  fi
  down "${a}_p$ph"
}
# Phase 1: direct and nothink.
arm S 1 "0 1 2"
arm T2 1 "0 1" --loop "$LQ" --passes 2
arm T3 1 "0 1" --loop "$LQ" --passes 3
if up P "$(armenv)" --draft "$D" --ctx 206848; then
  run nothink_Pesc_r0 items_nothink.jsonl --mode think --effort low --rep 0 --max-tokens 16384
  down P_p1
fi
# Futility check (frozen before the run): phase 2 runs only if phase 1 shows any sign of a gain.
python3 -IB "$EV/q1_stats.py" "$Q" --futility > "$Q/futility.txt" 2>&1; log "futility rc=$?: $(tail -1 "$Q/futility.txt" | cut -c1-200)"
if [ "$(tail -1 "$Q/futility.txt" | cut -d' ' -f1)" = CONTINUE ]; then
  arm S 2 "0 1 2"
  arm T2 2 "0 1" --loop "$LQ" --passes 2
  arm T3 2 "0 1" --loop "$LQ" --passes 3
  if up P "$(armenv)" --draft "$D" --ctx 206848; then
    run low_Pesc_r0 items_low.jsonl --mode think --effort xhigh --rep 0 --max-tokens 16384
    down P_p2
  fi
fi
g after
python3 -IB "$EV/q1_stats.py" "$Q" > "$Q/verdict.txt" 2>&1; log "stats rc=$?: $(tail -1 "$Q/verdict.txt" | cut -c1-200)"
log "Q1_DONE"
