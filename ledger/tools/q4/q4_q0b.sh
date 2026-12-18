#!/usr/bin/env bash
# Q0b (v3.0.450): difficulty calibration of the evalset for the Q phase (plan section 4.2: pick the depths where the deployed
# configuration passes 30-70%). Production is stopped (user, 2026-12-15) and stays stopped. Waits for Q0c (q0a_PF_F16S).
# One server, the production run.sh environment with the draft (ctx 206848), binary F. Dev seeds 20-29 (10 items per cell):
#   nothink  reasoning off, temperature 0.7 / top_p 0.8 (the card's non-thinking sampling), max_tokens 4096:
#            F1.perm 4,8,16,32  F1.reg 16,32,64,128  F2 4,6,10,18  F3 4,8,12,16
#   low      reasoning_effort low, the card's thinking sampling, max_tokens 16384:
#            F1.perm 16,32,64,128  F1.reg 64,128,256  F2 10,18,32  F3 8,12,16,24
#   xhigh    reasoning_effort xhigh, the same sampling, max_tokens 16384:
#            F1.perm 32,64,128,256  F1.reg 128,256  F2 18,32  F3 12,16,24
# Plus NEG (seeds 20-29) in each setting. Writes per-cell pass rate, mean tokens and length stops to calib.txt; decides nothing.
# usage (from $LAB): (setsid bash scratch/q4_q0b.sh <package commit> <binary name> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/q0b"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; F="$LAB/runs/q4/bin/${2:?binary}"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
PROD=openclaw-qwen38-next.service; EV="$LAB/scratch/evalset"
cd "$LAB" || exit 1
for _ in $(seq 1 1440); do grep -q -E "Q0A_DONE|guard rc=3" runs/q4/q0a_PF_F16S/STATUS 2>/dev/null && break; sleep 30; done
grep -q Q0A_DONE runs/q4/q0a_PF_F16S/STATUS 2>/dev/null || { log "Q0a (PF_F16S dropped) did not finish"; exit 1; }
[ -x "$F" ] || { log "missing binary"; exit 1; }
cp "$LAB/scratch/vocab_freq64k.txt" "$Q/" || exit 1
b() { python3 -IB "$EV/evalset.py" build --family "$1" --depths "$2" --seeds 20-29 --out "$Q/b.jsonl" >> "$Q/build.txt" 2>&1 && cat "$Q/b.jsonl" >> "$Q/items_$3.jsonl"; }
b F1.perm 4,8,16,32 nothink; b F1.reg 16,32,64,128 nothink; b F2 4,6,10,18 nothink; b F3 4,8,12,16 nothink; b NEG 1 nothink
b F1.perm 16,32,64,128 low; b F1.reg 64,128,256 low; b F2 10,18,32 low; b F3 8,12,16,24 low; b NEG 1 low
b F1.perm 32,64,128,256 xhigh; b F1.reg 128,256 xhigh; b F2 18,32 xhigh; b F3 12,16,24 xhigh; b NEG 1 xhigh
rm -f "$Q/b.jsonl"
log "package $PC; F $(sha256sum "$F" | cut -c1-16); items nothink $(wc -l < "$Q/items_nothink.jsonl") low $(wc -l < "$Q/items_low.jsonl") xhigh $(wc -l < "$Q/items_xhigh.jsonl"); prod $(systemctl is-active "$PROD")"
[ "$(systemctl is-active "$PROD")" = active ] && { log "production is running: not touching it"; exit 1; }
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

g before
used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB used)"; exit 1; }
env $(armenv) "$F" serve-qwen4 "$M" --draft "$D" --ctx 206848 --tmax 4096 --port 8794 > "$Q/serve.log" 2>&1 &
SP=$!
up=1; for _ in $(seq 1 900); do curl -sf localhost:8794/health > /dev/null && { up=0; break; }; kill -0 $SP 2>/dev/null || break; sleep 1; done
if [ $up = 0 ]; then
  log "up: $(grep -E 'loaded|proposing' "$Q/serve.log" | cut -c1-200 | tr '\n' ' ')"
  nice -n 10 python3 -IB "$EV/evalset_run.py" http://localhost:8794 "$Q/items_nothink.jsonl" "$Q/nothink.jsonl" --mode nothink --max-tokens 4096 > "$Q/nothink.txt" 2>&1
  log "nothink rc=$?: $(grep -c '"grade": "pass"' "$Q/nothink.jsonl") pass of $(wc -l < "$Q/nothink.jsonl")"
  for e in low xhigh; do
    nice -n 10 python3 -IB "$EV/evalset_run.py" http://localhost:8794 "$Q/items_$e.jsonl" "$Q/$e.jsonl" --mode think --effort $e --max-tokens 16384 > "$Q/$e.txt" 2>&1
    log "$e rc=$?: $(grep -c '"grade": "pass"' "$Q/$e.jsonl") pass of $(wc -l < "$Q/$e.jsonl")"
  done
else log "server did not come up: $(tail -3 "$Q/serve.log" | cut -c1-300 | tr '\n' ' ')"; fi
kill $SP 2>/dev/null; wait $SP 2>/dev/null
g after
python3 -IB - "$Q" > "$Q/calib.txt" 2>&1 <<'PY'
import json, statistics, sys
q = sys.argv[1]
for s in ("nothink", "low", "xhigh"):
    try: rs = [json.loads(l) for l in open("%s/%s.jsonl" % (q, s))]
    except OSError: continue
    cells = {}
    for r in rs: cells.setdefault((r["task"], r["depth"]), []).append(r)
    print("== %s" % s)
    print("%-8s %5s %3s %5s %4s %7s %7s %6s" % ("task", "depth", "n", "pass", "unk", "tok_med", "tok_max", "length"))
    for (t, d), v in sorted(cells.items()):
        tok = [r["completion_tokens"] or 0 for r in v]
        print("%-8s %5d %3d %5.2f %4d %7d %7d %6d" % (t, d, len(v), sum(r["grade"] == "pass" for r in v) / len(v),
              sum(r["grade"] == "unknown" for r in v), statistics.median(tok), max(tok), sum(r["finish"] == "length" for r in v)))
    tok = sum(r["completion_tokens"] or 0 for r in rs); sec = sum(r["secs"] for r in rs)
    print("total %d items, %d tokens, %.0f s, %.1f tok/s" % (len(rs), tok, sec, tok / sec if sec else 0))
PY
log "Q0B_DONE"
