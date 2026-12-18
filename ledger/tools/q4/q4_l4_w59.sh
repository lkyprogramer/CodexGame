#!/usr/bin/env bash
# L4 window 59 (v3.0.448): fork 427567e ASTRAL_Q4_IDX_K16=1 (B class): the indexer's block keys stored as f16, so the decode / verify
# block scores read half the bytes (window 55: 26.5 MB of f32 keys a layer at 204,800, 0.36 ms a decode step). Prefill scores keep
# their bits (they already round the keys to f16); decode / verify scores change.
# Arms: O = binary 4fdf4bf (production v3.0.445 files) with the v3.0.445 run.sh environment; P = the new binary, same environment
# (must equal O: K16 off); K = P + ASTRAL_Q4_IDX_K16=1.
#   S   selftest (new binary; blocks16, rt16 / mma16 bit for bit against the f32 kernels on the rounded keys).
#   V   qwen4-prof on doc_8192 and doc_204800 (plain decode and verify widths 1-8, twice), orders O P K and K P O; V_widths.txt.
#   P   qwen4-spec --n 256 on doc_204800, doc_8192, zh_8192 and rs_8192 (O P K): P's tokens must equal O's; K's are reported.
# Production stays stopped (user, 2026-12-15: until told to restore); the driver guard runs before and after every GPU step.
# usage (from $LAB): (setsid bash scratch/q4_l4_w59.sh <package commit> <binary> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/l4_w59"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; F="$LAB/runs/q4/bin/${2:?binary}"; FO="$LAB/runs/q4/bin/astral-q4-4fdf4bf0"; BASE=HY; QG="$LAB/runs/queue_20261207g"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
OV="$MODELS/qwen4/swift-attn-overlay@b4be5d4"
PROD=openclaw-qwen38-next.service
NC=/usr/local/cuda-12.3/bin/ncu
cd "$LAB" || exit 1
[ -x "$F" ] && [ -x "$FO" ] && [ -d "$OV" ] || { log "missing binary or overlay"; exit 1; }
log "package $PC; F $(sha256sum "$F" | cut -c1-16); FO $(sha256sum "$FO" | cut -c1-16); base $BASE"
export CUDA_MODULE_LOADING=EAGER
for v in $(compgen -v ASTRAL_); do unset "$v"; done
GUARD_BAD=0
finish() {
  if [ "$GUARD_BAD" = 0 ]; then log "production left stopped ($(systemctl is-active "$PROD"))"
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
cp "$LAB/runs/q4/l0_w1/doc_8192.ids" "$LAB/runs/q4/l0_w1/doc_204800.ids" "$LAB/scratch/vocab_freq64k.txt" "$LAB/runs/q4/l1_w3/zh_8192.ids" "$LAB/runs/q4/l1_w3/rs_8192.ids" "$Q/" || exit 1
cfg() { local c="ASTRAL_Q4_IQ_MRX=1 ASTRAL_Q4_TOPK_SEG=1 ASTRAL_Q4_DRAFT_ATTN2=1 ASTRAL_Q4_DRAFT_VOCAB=$Q/vocab_freq64k.txt ASTRAL_Q4_PAR=1 ASTRAL_Q4_IQ_DQ=1"; c="$c ASTRAL_Q4_ROUTER_FUSE=2 ASTRAL_Q4_AHEAD_V=16 ASTRAL_Q4_AHEAD_VMAX=3"; c="$c ASTRAL_Q4_HEAD=hybrid ASTRAL_Q4_PF_F16S=1 ASTRAL_Q4_TOPK5=1"; c="$c ASTRAL_Q4_DENSE_LOW=gdn,qsa,shared,ple ASTRAL_Q4_DENSE_Q6=1 ASTRAL_Q4_IQ_DQ3=1"; c="$c ASTRAL_Q4_SNAP_BATCH=1 ASTRAL_Q4_REC_DIRECT=1 ASTRAL_Q4_DENSE_TC_MIN=2 ASTRAL_Q4_HC_MIX_TC=2 ASTRAL_Q4_BF16_TC_MIN=2"; case $1 in O|P) echo "$c";; K) echo "$c ASTRAL_Q4_IDX_K16=1";; esac; }
bin() { if [ "$1" = O ]; then echo "$FO"; else echo "$F"; fi; }
g before
trap finish EXIT
sudo -n /usr/bin/systemctl stop "$PROD"; log "prod stop rc=$?"
for i in $(seq 90); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
log "GPU after stop: $(nvidia-smi --query-gpu=memory.used,clocks.sm,temperature.gpu,power.draw --format=csv,noheader)"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$D"/*.safetensors "$IQ" "$OV"/* > /dev/null 2>&1; log "page cache: read in $(( $(date +%s) - t0 )) s"
busy S || { timeout 1800 "$F" selftest > "$Q/S_selftest.txt" 2>&1; log "S rc=$?: $(grep -c ^PASS "$Q/S_selftest.txt") PASS, $(grep -c ^FAIL "$Q/S_selftest.txt") FAIL; k16: $(grep -A1 -E "idx_blocks16|idx_score_rt16" "$Q/S_selftest.txt" | grep -c "^PASS") PASS, $(grep -A1 "astral_q4_idx_blocks16" "$Q/S_selftest.txt" | tail -2 | tr '\n' ' ' | cut -c1-360)"; g S; }
# V
W2=1,2,3,4,5,6,7,8,1,2,3,4,5,6,7,8
for c in doc_8192 doc_204800; do for o in 1 2; do
  if [ $o = 1 ]; then order="O P K"; else order="K P O"; fi
  for k in $order; do
    s="V_${c}_$k$o"; busy "$s" && continue
    env $E $(cfg $k) timeout 1800 "$(bin $k)" qwen4-prof "$M" "$Q/$s" --capacity 206848 --tmax 4096 --decode 64 --verify $W2 --reps 16 --gap-ms 100 --draft "$D" @"$Q/$c.ids" > "$Q/$s.log" 2>&1
    log "$s rc=$?: $(grep -E '^qwen4-prof: [0-9]+ phases|rror' "$Q/$s.log" | tail -1 | cut -c1-200)"; g "$s"
  done
done; done
# P
for c in doc_204800 doc_8192 zh_8192 rs_8192; do
  for k in O P K; do
    s="P_${c}_${k}1"; busy "$s" && continue
    env $E $(cfg $k) timeout 3600 "$(bin $k)" qwen4-spec "$M" "$D" "$Q/$s" --n 256 --capacity 206848 --tmax 4096 @"$Q/$c.ids" > "$Q/$s.log" 2>&1
    log "$s rc=$?: $(grep -E '^qwen4-spec|rror' "$Q/$s.log" | tail -1 | cut -c1-200)"; g "$s"
  done
done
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
for c in ("doc_204800", "doc_8192", "zh_8192", "rs_8192"):
    a = R.get("%s_O1" % c)
    for m in ("P", "K"):
        b = R.get("%s_%s1" % (c, m))
        if a and b:
            sa, sb = a["spec"]["tokens"], b["spec"]["tokens"]
            first = next((i for i, (x, y) in enumerate(zip(sa, sb)) if x != y), None)
            print("SAME %s %s: plain %s spec %s (first difference %s)" % (c, m, a["plain"]["tokens"] == b["plain"]["tokens"], sa == sb, first))
        else: print("SAME %s %s: missing" % (c, m))
PY
python3 -IB - "$Q" > "$Q/V_widths.txt" 2>&1 <<'PY'
import collections, glob, json, os, sys
q = sys.argv[1]
acc = collections.defaultdict(lambda: collections.defaultdict(list))
for f in sorted(glob.glob(os.path.join(q, "V_*.json"))):
    try: d = json.load(open(f))
    except (OSError, ValueError): continue
    b = os.path.basename(f)[2:-5]
    c, k = b.rsplit("_", 1)
    k = k[:-1]
    for p in d["phases"]:
        if p["name"] == "decode": acc[(c, k)]["plain"].append(p["wall_ms"] / p["launches"])
        elif p.get("steady_reps"): acc[(c, k)][p["rows"]].append(p["steady_wall_ms"] / p["steady_reps"])
print("text arm plain w1 w2 w3 w4 w5 w6 w7 w8 (ms, steady, both orders)")
for (c, k), v in sorted(acc.items()):
    print(c, k, " ".join("%.2f" % (sum(v[w]) / len(v[w])) if v[w] else "-" for w in ["plain"] + list(range(1, 9))))
PY
log "summary: $(tr '\n' '|' < "$Q/summary.txt" | cut -c1-1900)"
g after
log "L4_W59_DONE"
