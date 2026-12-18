#!/usr/bin/env bash
# Q4-17Q F0 pilot (exploration only, no verdict; v3.0.247): ISTA-DASLab GSQ-RCO <variant> (the complete official GGUF,
# revision 44ffdcf) on llama.cpp 1579b02 through xm-llama-score (tools/xm/llama), before any IQ kernel is written.
#   lineage  (IQ3_S only, CPU) scratch/qm_lineage.py: routed experts of layers 0 / 1 / 2 / 39 (4 experts each) against the
#            official BF16 checkpoint and RadixArk NVFP4; router and HC norms must be equal, the shared expert at Q8_0 error
#   E1       XM-02's 299 E1 jobs with XM-02's arguments (-ngl 999 --n-cpu-moe 3 -b 2048 -ub 512 -t 16)
#   N        M2a's long-document bins (5, to 126,976 tokens), --n-cpu-moe 10; UD-Q4_K_M on the same jobs and arguments
#            (IQ3_S run only), so the two differ only in the first file
#   N200     the 200,704 bin, --n-cpu-moe 10
# n-gram table: UD-Q4_K_M's second file (IQ4_NL), linked as the variant's second file (both sets: split.count 2,
# split.tensors.count 912); ISTA's own evaluation used the BF16 table. Comparisons (q4_nll_compare.py): against XM-02's
# UD-Q4_K_M (same engine and table) and against M2a's R0 arm k (queue 2026-12-07e, this lab's engine).
# Waits for the variant's download (DL_STATUS) and for the M4-C D0 to end; guard before and after each GPU run.
# usage (from $LAB): (setsid bash scratch/q4_qm_f0.sh <package commit> IQ3_S|IQ3_XXS > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
PC=${1:?package commit}; V=${2:?variant}
case $V in IQ3_S|IQ3_XXS) ;; *) echo "variant: IQ3_S or IQ3_XXS" >&2; exit 1 ;; esac
Q="$LAB/runs/q4/qm_f0_$V"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q/m"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
cd "$LAB" || exit 1
XB="$LAB/build/xm-llama-1579b02/xm-llama-score"; COMMIT=1579b02545274244eb159d204218d8dfab37baf0
IS="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf"; UD="$MODELS/qwen4/unsloth-qwen4-35b-a3b-gguf@85a5118/UD-Q4_K_M"
RA="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; BF="$MODELS/qwen4/qwen-qwen4-35b-a3b@849378c"
TOK="$BF/tokenizer-compat/tokenizer.json"; UD2="$UD/Qwen4-35B-A3B-UD-Q4_K_M-00002-of-00002.gguf"
X2="$LAB/runs/xm/xm02_llama_20261205T044820Z"; E7="$LAB/runs/queue_20261207e"; QS="$LAB/runs/q4/qm_f0_IQ3_S"
PY="$LAB/venv/bin/python"; PYC="$LAB/venv-convert/bin/python"
S1="Qwen4-35B-A3B-GSQ-RCO-$V-00001-of-00002.gguf"
log "package $PC; variant $V; waiting for the download"
for _ in $(seq 1 480); do grep -qE " DONE $S1|want| attempt 6 " "$IS/DL_STATUS" 2>/dev/null && break; sleep 30; done
grep -q " DONE $S1" "$IS/DL_STATUS" || { log "download not done: $(tail -1 "$IS/DL_STATUS")"; exit 1; }
ln -s "$IS/$S1" "$Q/m/$S1" && ln -s "$UD2" "$Q/m/Qwen4-35B-A3B-GSQ-RCO-$V-00002-of-00002.gguf" || { log "links failed"; exit 1; }
if [ "$V" = IQ3_S ]; then
  OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 nice -n 19 "$PYC" -I scratch/qm_lineage.py "$IS/$S1" "$RA" "$BF" "$Q/lineage.json" > "$Q/lineage.txt" 2> "$Q/lineage.err"
  log "lineage rc=$?"
fi
log "waiting for the M4-C D0 and any other qm_f0 run"
busyq() {  # the M4-C D0, or (for IQ3_XXS) the IQ3_S pilot, still running
  pgrep -f "scratch/q4_m4c_[d]0.sh" > /dev/null && return 0
  [ "$V" != IQ3_S ] && pgrep -f "scratch/q4_qm_f[0].sh [0-9a-f]+ IQ3_S" > /dev/null && return 0
  return 1
}
for _ in $(seq 1 720); do busyq || break; sleep 30; done
busyq && { log "the M4-C D0 or the IQ3_S pilot is still running"; exit 1; }
grep -q "guard rc=3" "$LAB/runs/q4/m4c_d0/STATUS" 2>/dev/null && { log "the M4-C D0 stopped on guard rc=3"; exit 3; }
ionice -c3 nice -n 19 sha256sum "$IS/$S1" "$UD2" > "$Q/assets.sha256" || { log "asset hash failed"; exit 1; }
ASHA=$(sha256sum "$Q/assets.sha256" | cut -c1-64); AUD=$(sha256sum "$X2/assets.sha256" | cut -c1-64)
XSHA=$(sha256sum "$XB" | cut -c1-64); TSHA=$(sha256sum "$TOK" | cut -c1-64)
log "assets $ASHA: $(cut -c1-16 "$Q/assets.sha256" | tr '\n' ' ')"
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
busy() { local used; used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -ge 1024 ] && { log "$1 rc=98: GPU busy ($used MiB used)"; return 0; }; return 1; }
runl() {  # tag, stem, model (first file), asset sha, model id, llama args, jobs
  local tag=$1 stem=$2 m=$3 asha=$4 mid=$5 args=$6 jobs=$7 S c
  busy "$tag" && return
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 200 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  env -u CUDA_VISIBLE_DEVICES XM_ENGINE=llama.cpp XM_MODEL="$mid" XM_MODEL_ID="$mid" XM_ENGINE_COMMIT=$COMMIT XM_BINARY_SHA256="$XSHA" \
    XM_ASSET_SHA256="$asha" XM_PROFILE="diag/qm-f0/$mid" XM_TOKENIZER_SHA256="$TSHA" XM_LLAMA_ARGS="$args" \
    timeout 7200 "$XB" xm-score "$m" "$jobs" "$Q/$stem.jsonl" > "$Q/$stem.log" 2>&1; c=$?
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(tail -1 "$Q/$stem.log" | cut -c1-160)"
  g "$stem"
}
A3="-ngl 999 --n-cpu-moe 3 -b 2048 -ub 512 -t 16"; A10="-ngl 999 --n-cpu-moe 10 -b 2048 -ub 512 -t 16"
MID="qwen4-35b-a3b/ista-gsq-rco-$(echo "$V" | tr 'A-Z_' 'a-z-')"
g before
runl "E1 $V" E1 "$Q/m/$S1" "$ASHA" "$MID" "$A3" "$X2/e1.jobs.jsonl"
runl "N $V" N "$Q/m/$S1" "$ASHA" "$MID" "$A10" "$E7/lb.jsonl"
[ "$V" = IQ3_S ] && runl "N UD-Q4_K_M" N_ud "$UD/Qwen4-35B-A3B-UD-Q4_K_M-00001-of-00002.gguf" "$AUD" qwen4-35b-a3b/unsloth-UD-Q4_K_M "$A10" "$E7/lb.jsonl"
runl "N200 $V" N200 "$Q/m/$S1" "$ASHA" "$MID" "$A10" "$E7/lb200.jsonl"
g after
cmpn() { nice -n 19 "$PY" -I scratch/q4_nll_compare.py "$1" "$2" > "$Q/cmp_$3.json" 2> "$Q/cmp_$3.err"; log "cmp $3 rc=$?"; }
cmpn "$X2/e1.jsonl" "$Q/E1.jsonl" E1_vs_ud
cmpn "$E7/E_k.jsonl" "$Q/E1.jsonl" E1_vs_r0k
cmpn "$E7/E_k.jsonl" "$X2/e1.jsonl" E1ud_vs_r0k
cmpn "$QS/N_ud.jsonl" "$Q/N.jsonl" N_vs_ud
cmpn "$E7/N_k.jsonl" "$Q/N.jsonl" N_vs_r0k
cmpn "$E7/N_k.jsonl" "$QS/N_ud.jsonl" Nud_vs_r0k
cmpn "$E7/N200_k.jsonl" "$Q/N200.jsonl" N200_vs_r0k
[ "$V" = IQ3_XXS ] && { cmpn "$QS/E1.jsonl" "$Q/E1.jsonl" E1_vs_iq3s; cmpn "$QS/N.jsonl" "$Q/N.jsonl" N_vs_iq3s; }
"$PY" -I - "$Q" > "$Q/cmp.txt" 2>&1 <<'PY'
import glob, json, os, sys
q = sys.argv[1]
for p in sorted(glob.glob(os.path.join(q, "cmp_*.json"))):
    s = os.path.basename(p)[4:-5]
    try:
        j = json.load(open(p))
    except (OSError, ValueError):
        print(s, "MISSING"); continue
    if j.get("errors"):
        print(s, "errors", j["errors"][:3]); continue
    r = j["result"]
    print(s, "items %d tokens %d pooled %.5f ci95 %.5f..%.5f mean|d| %.4f share>0.05 %.4f" % (r["items"], r["tokens"], r["pooled_ratio"],
          r["pooled_ci95"][0], r["pooled_ci95"][1], r["mean_abs_token_delta"], r["share_tokens_delta_over_0_05"]))
    for g, v in r["groups"].items():
        print("   ", g, "items %d ratio %.5f" % (v["items"], v["ratio"]))
PY
log "F0_DONE"
