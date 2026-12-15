#!/usr/bin/env bash
# L4 window 46 (v3.0.438): fork b174aca. ASTRAL_Q4_SNAP_BATCH=1 snapshots the speculative GDN / PLE state before every verify, and
# restores it after a partly accepted one, with one chunked-copy launch each (astral_q4_copy_chunks) instead of one
# cuMemcpyDtoDAsync per buffer (61 on trunk; ledger D2b: the host issuing them left the device idle 0.45 ms per round at 204,800).
# The same bytes. Arms (same binary): P = production v3.0.436 (run.sh environment); S = P + ASTRAL_Q4_SNAP_BATCH=1.
#   X   qwen4-txn --state-commit --tail 64, arms txn,gdn,ple,replay,overrun,hist, on the Q4-08 p2 prompt, P and S.
#   P   qwen4-spec --n 256 on doc_204800 and doc_8192 (orders P S and S P), doc_32768, zh_8192 and rs_8192 (P S): S's plain and
#       spec tokens must equal P's; spec decode ms and rounds.
# Production is stopped for the window and started at the end; the driver guard runs before and after every GPU step.
# usage (from $LAB): (setsid bash scratch/q4_l4_w46.sh <package commit> <binary> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/l4_w46"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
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
cp "$LAB/runs/q4/l0_w1/doc_8192.ids" "$LAB/runs/q4/l0_w1/doc_204800.ids" "$LAB/scratch/vocab_freq64k.txt" "$QG/doc_32768.ids" "$LAB/runs/q4/ref_20261204T212425Z/p2.ids" "$LAB/runs/q4/l1_w3/zh_8192.ids" "$LAB/runs/q4/l1_w3/rs_8192.ids" "$Q/" || exit 1
cfg() { local c="ASTRAL_Q4_IQ_MRX=1 ASTRAL_Q4_TOPK_SEG=1 ASTRAL_Q4_DRAFT_ATTN2=1 ASTRAL_Q4_DRAFT_VOCAB=$Q/vocab_freq64k.txt ASTRAL_Q4_PAR=1 ASTRAL_Q4_IQ_DQ=1"; c="$c ASTRAL_Q4_ROUTER_FUSE=2 ASTRAL_Q4_AHEAD_V=16 ASTRAL_Q4_AHEAD_VMAX=3"; c="$c ASTRAL_Q4_HEAD=hybrid ASTRAL_Q4_PF_F16S=1 ASTRAL_Q4_TOPK5=1"; c="$c ASTRAL_Q4_DENSE_LOW=gdn,qsa,shared,ple ASTRAL_Q4_DENSE_Q6=1 ASTRAL_Q4_IQ_DQ3=1"; case $1 in P) echo "$c";; S) echo "$c ASTRAL_Q4_SNAP_BATCH=1";; esac; }
g before
trap finish EXIT
sudo -n /usr/bin/systemctl stop "$PROD"; log "prod stop rc=$?"
for i in $(seq 90); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
log "GPU after stop: $(nvidia-smi --query-gpu=memory.used,clocks.sm,temperature.gpu,power.draw --format=csv,noheader)"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$D"/*.safetensors "$IQ" "$OV"/* > /dev/null 2>&1; log "page cache: read in $(( $(date +%s) - t0 )) s"
# X
for k in P S; do
  s="X_$k"; busy "$s" && continue
  env $E $(cfg $k) timeout 3600 "$F" qwen4-txn "$M" "$Q/$s" --tail 64 --state-commit --arms txn,gdn,ple,replay,overrun,hist @"$Q/p2.ids" > "$Q/$s.log" 2>&1
  log "$s rc=$?: $(grep -E '^qwen4-txn|rror|arm' "$Q/$s.log" | tail -8 | cut -c1-200 | tr '\n' '|')"; g "$s"
done
# P
for c in doc_204800 doc_8192 doc_32768 zh_8192 rs_8192; do for o in 1 2; do
  case $c in doc_204800|doc_8192) ;; *) [ $o = 2 ] && continue;; esac
  if [ $o = 1 ]; then order="P S"; else order="S P"; fi
  for k in $order; do
    s="P_${c}_$k$o"; busy "$s" && continue
    env $E $(cfg $k) timeout 3600 "$F" qwen4-spec "$M" "$D" "$Q/$s" --n 256 --capacity 206848 --tmax 4096 @"$Q/$c.ids" > "$Q/$s.log" 2>&1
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
    print("%-20s weights %d plain prefill %.0f ms decode %.3f ms/token; spec prefill %.0f ms decode %.0f ms %d rounds; equal %s" % (k, d["memory"]["weight_bytes"], p["prefill_ms"], p["decode_ms"] / p["steps"], s["prefill_ms"], s["decode_ms"], len(s["rounds"]), s["equal_to_plain"]))
for c, o in (("doc_204800", "1"), ("doc_204800", "2"), ("doc_8192", "1"), ("doc_8192", "2"), ("doc_32768", "1"), ("zh_8192", "1"), ("rs_8192", "1")):
    a, b = R.get("%s_P%s" % (c, o)), R.get("%s_S%s" % (c, o))
    if a and b: print("SAME %s%s: plain %s spec %s; spec decode %.0f -> %.0f ms (%.4f), rounds %d -> %d" % (c, o, a["plain"]["tokens"] == b["plain"]["tokens"], a["spec"]["tokens"] == b["spec"]["tokens"], a["spec"]["decode_ms"], b["spec"]["decode_ms"], b["spec"]["decode_ms"] / a["spec"]["decode_ms"], len(a["spec"]["rounds"]), len(b["spec"]["rounds"])))
    else: print("SAME %s%s: missing" % (c, o))
PY
log "summary: $(tr '\n' '|' < "$Q/summary.txt" | cut -c1-1900)"
g after
log "L4_W46_DONE"
