#!/usr/bin/env bash
# Q4-21 DG probe (v3.0.394, exploration, no verdict): where the 200K cold request's server prefill goes beyond the bare
# prefill. Same binary as the deployment (fork 22). Arms: D = the deployment; N = D with --no-draft (and no spec sampling);
# M = D without host marks (no REUSE_CK / REUSE_TAIL / REUSE_END*). Rounds D1 N1 M1 M2 N2 D2, each q4_http_ux2.py think 204800
# (--grow 4, --answer-tokens 4096) and think 32768; the cold request's prefill_ms from the request log.
# usage (from $LAB): (setsid bash scratch/q4_dg_probe.sh <package commit> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/dg_probe"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}
F="$LAB/runs/q4/bin/astral-q4-5b140dfe"
CORPUS="$LAB/runs/t17/inputs/corpus.txt"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
[ -x "$F" ] || { log "missing binary"; exit 1; }
bash scratch/safe_io.sh || { log "timing phase: not running"; exit 1; }
log "package $PC; F $(sha256sum "$F" | cut -c1-16); self-check $(cut -c1-120 "$Q/self_check.json")"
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
OV="$MODELS/qwen4/swift-attn-overlay@b4be5d4"
[ -s "$OV/MANIFEST.json" ] || { log "no overlay"; exit 1; }
armenv() {
  local b="$H18 ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_DRAFT_FLOOR=0.35 ASTRAL_Q4_REUSE=1 ASTRAL_Q4_TOK_CACHE=1 ASTRAL_Q4_DFEED_TAIL=1 ASTRAL_Q4_TOK_PAR=1 ASTRAL_Q4_GPU_SAMPLE=1 ASTRAL_Q4_PLE_WARM=1 ASTRAL_Q4_TOK_PAR_MIN=16384 ASTRAL_Q4_TOK_PREFIX=1 ASTRAL_Q4_PF_NL0=1 ASTRAL_Q4_OVERLAY=$OV"
  local mk="ASTRAL_Q4_REUSE_CK=8192 ASTRAL_Q4_REUSE_TAIL=2 ASTRAL_Q4_REUSE_END=256 ASTRAL_Q4_REUSE_END_IN=1 ASTRAL_Q4_REUSE_END_IN_MIN=65536"
  case $1 in D) echo "$b $mk ASTRAL_Q4_SPEC_SAMPLE=1" ;; N) echo "$b $mk" ;; M) echo "$b ASTRAL_Q4_SPEC_SAMPLE=1" ;; esac
}
servargs() { case $1 in N) echo "--no-draft --ctx 206848" ;; *) echo "--draft $D --ctx 206848" ;; esac; }
arm() {
  local a=$1 r=$2 SP up used
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$a $r: GPU busy ($used MiB used)"; return; }
  env $(armenv $a) ASTRAL_REQUEST_LOG="$Q/reqlog_${a}_$r.jsonl" "$F" serve-qwen4 "$M" $(servargs $a) --tmax 4096 --port 8794 > "$Q/serve_${a}_$r.log" 2>&1 &
  SP=$!
  up=1; for _ in $(seq 1 600); do curl -sf localhost:8794/health > /dev/null && { up=0; break; }; kill -0 $SP 2>/dev/null || break; sleep 1; done
  if [ $up = 0 ]; then
    log "$a r$r up"
    for n in 204800 32768; do
      timeout 3600 python3 -IB scratch/q4_http_ux2.py http://localhost:8794 "$CORPUS" $n "dg-r$r-$n" "$Q/ux_${a}_$r.jsonl" --think --grow 4 --answer-tokens 4096 >> "$Q/ux.err" 2>&1
      log "$a r$r think $n rc=$?"
    done
  else log "$a r$r: server did not come up: $(tail -2 "$Q/serve_${a}_$r.log" | tr '\n' ' ')"; fi
  kill $SP 2>/dev/null; wait $SP 2>/dev/null
  g "${a}_$r"
}
g before
used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB used)"; exit 1; }
arm D 1; arm N 1; arm M 1; arm M 2; arm N 2; arm D 2
g after
python3 -IB - "$Q" > "$Q/verdict.txt" 2>&1 <<'PY'
import json, os, sys
q = sys.argv[1]
def lines(p):
    try: return [json.loads(l) for l in open(p) if l.strip()]
    except (OSError, ValueError): return []
for n in (204800, 32768):
    for a in "DNM":
        row = []
        for r in (1, 2):
            ends = {x["request_id"]: x["data"] for x in lines(os.path.join(q, "reqlog_%s_%d.jsonl" % (a, r))) if x.get("event") == "request_end"}
            for x in lines(os.path.join(q, "ux_%s_%d.jsonl" % (a, r))):
                if x["tokens_target"] == n and x["req"] == "cold":
                    e = ends.get(x["id"], {})
                    row.append("prefill %.0f first_valid %.0f prompt %s marks %s" % (e.get("prefill_ms") or 0, x["first_valid_ms"] or 0, e.get("prompt_tokens"), (e.get("marks") or [None])[0]))
        print("%d %s: %s" % (n, a, " | ".join(row)))
print("DG done")
PY
log "verdict: $(grep -E '^(2|3|DG)' "$Q/verdict.txt" | tr '\n' '|' | cut -c1-1200)"
log "DG_DONE"
