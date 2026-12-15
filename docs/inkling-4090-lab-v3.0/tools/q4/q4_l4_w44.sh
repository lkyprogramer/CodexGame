#!/usr/bin/env bash
# L4 window 44 (v3.0.436): window 43 found tmax 8192 bit for bit and 200K prefill -3.5%, but +1.3 GB of device memory, more than the
# 1.1 GB the park regression's big phase left (196K main session parked beside subagents, peak 23,420 MiB). Here:
#   P   qwen4-spec --n 128, arms K4 (production v3.0.436 environment, tmax 4096) and K6 (tmax 6144): doc_204800 (K4 K6, K6 K4) and
#       doc_32768 (K4 K6); K6's tokens must equal K4's.
#   B   the park gate's big phase (pk_gate.py big: 196K main conversation A with subagents B, D, E interleaved) on a lab server with
#       the production environment (q4_pk_serve3.sh) at tmax 4096, 6144 and 8192: the unpark first outputs and the memory peak.
# Production is stopped for the window and started at the end; the driver guard runs before and after every GPU step.
# usage (from $LAB): (setsid bash scratch/q4_l4_w44.sh <package commit> <binary> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/l4_w44"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; F="$LAB/runs/q4/bin/${2:?binary}"; BASE=HY; QG="$LAB/runs/queue_20261207g"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
OV="$MODELS/qwen4/swift-attn-overlay@b4be5d4"
PROD=openclaw-qwen38-next.service
NC=/usr/local/cuda-12.3/bin/ncu
cd "$LAB" || exit 1
[ -x "$F" ] && [ -d "$OV" ] || { log "missing binary or overlay"; exit 1; }
log "package $PC; F $(sha256sum "$F" | cut -c1-16); base $BASE"
export CUDA_MODULE_LOADING=EAGER
for v in $(compgen -v ASTRAL_); do unset "$v"; done
GUARD_BAD=0
finish() {
  if [ "$GUARD_BAD" = 0 ]; then sudo -n /usr/bin/systemctl start "$PROD"; log "prod start rc=$? ($(systemctl is-active "$PROD"))"
  else log "guard failed: production left stopped"; fi
}
g() { guard > "$Q/guard_$1.txt" 2>&1 || { GUARD_BAD=1; log "guard rc=3 at $1"; exit 3; }; }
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
E="CUDA_MODULE_LOADING=EAGER $H18 ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_DRAFT_FLOOR=0.35 ASTRAL_Q4_PF_NL0=1 ASTRAL_Q4_OVERLAY=$OV ASTRAL_GDN_R8U=5 ASTRAL_Q4_HC_MIX64=1"
busy() { local used; used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -ge 1024 ] && { log "$1 rc=98: GPU busy ($used MiB used)"; return 0; }; return 1; }
cp "$LAB/runs/q4/l0_w1/doc_8192.ids" "$LAB/runs/q4/l0_w1/doc_204800.ids" "$LAB/scratch/vocab_freq64k.txt" "$QG/doc_32768.ids" "$Q/" || exit 1
cfg() { local c="ASTRAL_Q4_IQ_MRX=1 ASTRAL_Q4_TOPK_SEG=1 ASTRAL_Q4_DRAFT_ATTN2=1 ASTRAL_Q4_DRAFT_VOCAB=$Q/vocab_freq64k.txt ASTRAL_Q4_PAR=1 ASTRAL_Q4_IQ_DQ=1"; c="$c ASTRAL_Q4_ROUTER_FUSE=2 ASTRAL_Q4_AHEAD_V=16 ASTRAL_Q4_AHEAD_VMAX=3"; c="$c ASTRAL_Q4_HEAD=hybrid ASTRAL_Q4_PF_F16S=1 ASTRAL_Q4_TOPK5=1"; c="$c ASTRAL_Q4_DENSE_LOW=gdn,qsa,shared,ple ASTRAL_Q4_DENSE_Q6=1 ASTRAL_Q4_IQ_DQ3=1"; case $1 in K4) echo "$c ASTRAL_Q4_TMAX=4096";; K6) echo "$c ASTRAL_Q4_TMAX=6144";; esac; }
g before
trap finish EXIT
sudo -n /usr/bin/systemctl stop "$PROD"; log "prod stop rc=$?"
for i in $(seq 90); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
log "GPU after stop: $(nvidia-smi --query-gpu=memory.used,clocks.sm,temperature.gpu,power.draw --format=csv,noheader)"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$D"/*.safetensors "$IQ" "$OV"/* > /dev/null 2>&1; log "page cache: read in $(( $(date +%s) - t0 )) s"
# P
for c in doc_204800 doc_32768; do for o in 1 2; do
  case $c in doc_204800) ;; *) [ $o = 2 ] && continue;; esac
  case $c$o in doc_2048002) order="K6 K4";; *) order="K4 K6";; esac
  for k in $order; do
    s="P_${c}_$k$o"; busy "$s" && continue
    env $E $(cfg $k) timeout 3600 "$F" qwen4-spec "$M" "$D" "$Q/$s" --n 128 --capacity 206848 --tmax $([ $k = K6 ] && echo 6144 || echo 4096) @"$Q/$c.ids" > "$Q/$s.log" 2>&1
    log "$s rc=$?: $(grep -E '^qwen4-spec|rror' "$Q/$s.log" | tail -1 | cut -c1-200)"; g "$s"
  done
done; done
python3 -IB - "$Q" > "$Q/summary.txt" 2>&1 <<'PY'
import glob, json, os, sys
q = sys.argv[1]
R = {}
for f in sorted(glob.glob(os.path.join(q, "P_*.json"))):
    try: d = json.load(open(f))
    except (OSError, ValueError): continue
    R[os.path.basename(f)[2:-5]] = d
for k, d in R.items():
    p, s = d["plain"], d["spec"]
    mk = {m["mark"]: m["used"] for m in d["memory"]["used"]}
    print("%-18s tmax %s end used %d MiB free %d MiB weights %d plain prefill %.0f ms decode %.3f ms/token; spec prefill %.0f ms decode %.0f ms %d rounds; equal %s" % (k, d.get("tmax"), mk.get("end", 0) >> 20, (d["memory"]["total"] - mk.get("end", 0)) >> 20, d["memory"]["weight_bytes"], p["prefill_ms"], p["decode_ms"] / p["steps"], s["prefill_ms"], s["decode_ms"], len(s["rounds"]), s["equal_to_plain"]))
for c, o in (("doc_204800", "1"), ("doc_204800", "2"), ("doc_32768", "1")):
    a, b = R.get("%s_K4%s" % (c, o)), R.get("%s_K6%s" % (c, o))
    if a and b: print("SAME %s%s: plain %s spec %s" % (c, o, a["plain"]["tokens"] == b["plain"]["tokens"], a["spec"]["tokens"] == b["spec"]["tokens"]))
    else: print("SAME %s%s: missing" % (c, o))
PY
log "summary: $(tr '\n' '|' < "$Q/summary.txt" | cut -c1-1900)"
# B
serve() {
  local ph=$1 tm=$2
  ( env -i HOME="$HOME" PATH="$PATH" PKTMAX=$tm ASTRAL_REQUEST_LOG="$Q/$ph.requests.jsonl" PKBIN="$F" PKPORT=18344 setsid sh scratch/q4_pk_serve3.sh > "$Q/$ph.serve.log" 2>&1 < /dev/null & echo $! > "$Q/$ph.pid" )
  for i in $(seq 1 120); do sleep 5; curl -sf http://127.0.0.1:18344/ready > /dev/null && { log "$ph ready after $((i*5)) s"; return 0; }; done
  log "$ph not ready: $(tail -2 "$Q/$ph.serve.log" | tr '\n' ' ' | cut -c1-300)"; return 1
}
stopsv() { local p; p=$(cat "$Q/$1.pid"); pkill -TERM -s "$p" 2>/dev/null || kill "$p"; for i in $(seq 1 60); do sleep 1; pgrep -s "$p" > /dev/null || break; done; sleep 3; }
for tm in 4096 6144 8192; do
  ph=big_t$tm; busy "$ph" && continue
  if serve $ph $tm; then
    nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$ph.mem.txt" 2>/dev/null & MP=$!
    mkdir -p "$Q/$ph"
    timeout 3000 python3 -I scratch/pk_gate.py big "$Q/$ph" runs/t17/inputs/corpus.txt > "$Q/$ph.out" 2>&1; rc=$?
    kill $MP
    log "$ph rc=$rc: peak $(sort -n "$Q/$ph.mem.txt" | tail -1) MiB; $(tail -4 "$Q/$ph.out" | tr '\n' ' ' | cut -c1-600)"
  fi
  stopsv $ph; g "$ph"
done
g after
log "L4_W44_DONE"
