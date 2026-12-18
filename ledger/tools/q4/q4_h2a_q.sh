#!/usr/bin/env bash
# Q4-17Q H2a quality pilot (exploration only, no verdict; v3.0.252). Binary F = astral-q4-<$2> (fork 7671454, built by
# q4_h2a_check.sh). H-S = arm k (P1 + dense Q8_0 + FP8 K / V, M2a's xm-score arm) + ASTRAL_Q4_EXPERTS_GGUF=IQ3_S shard 1.
#   E   E1 (M2a's e1.jobs), N the long-document bins, N200 the 200,704 bin: against M2a's E_k / N_k / N200_k (R0) and
#       against the F0 llama.cpp IQ3_S runs (full GGUF: same experts, other dense / attention numerics) as a bug check.
# The generic IQ GEMV is the slow path (H2b not done), so these only judge correctness and quality, not speed.
# usage (from $LAB): (setsid bash scratch/q4_h2a_q.sh <package commit> <F commit, full> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/h2a_q"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; E7="$LAB/runs/queue_20261207e"; PY="$LAB/venv/bin/python"; QS="$LAB/runs/q4/qm_f0_IQ3_S"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
log "package $PC; F $FC $(sha256sum "$F" | cut -c1-16)"
pgrep -f "scratch/q4_[a-z0-9_]*(smoke|check|queue|d0|f0)[a-z0-9_]*\.sh" > /dev/null && { log "another q4 job is running"; exit 1; }
grep -E "/(e1\.jobs|lb|lb200)\.jsonl$" "$E7/inputs.sha256" | sha256sum -c --quiet - || { log "M2a E1 / long-document jobs changed"; exit 1; }
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX ASTRAL_Q4_PROFILE ASTRAL_Q4_DENSE_KEEP ASTRAL_Q4_ARENA ASTRAL_Q4_DRAFT ASTRAL_SPEC_LOG ASTRAL_SAMPLE ASTRAL_Q4_IDX_ROWS ASTRAL_Q4_SPARSE_G ASTRAL_GDN_TWOPASS ASTRAL_Q4_DENSE_MMA ASTRAL_Q4_PLE_READERS ASTRAL_Q4_EXPERTS_GGUF
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
export ASTRAL_Q4_PROFILE=P0 XM_ENGINE=astral XM_MODEL=qwen4-35b-a3b/radixark-nvfp4 XM_PROFILE=qwen4/astral/P0 XM_MODEL_ID=qwen4-35b-a3b/radixark-nvfp4 \
  XM_ENGINE_COMMIT="$FC" XM_BINARY_SHA256="$(sha256sum "$F" | cut -d' ' -f1)" \
  XM_ASSET_SHA256=b3251d9a02dbf8b02fafffc9debc92ee461a46841d4d5330f7834834cdd9aedf \
  XM_TOKENIZER_SHA256=acfb8b5f1aefe5b6705cb33f4bd82e0525efcd6c26658f26a15397696983262e
E="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_EXPERTS_GGUF=$IQ"
run() {  # tag, stem, astral words...
  local tag=$1 stem=$2 used S c; shift 2
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return; }
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  t0=$(date +%s); env $E timeout 10800 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB ($(( $(date +%s) - t0 )) s): $(grep -E '^xm-score|rror' "$Q/$stem.log" | tail -1 | cut -c1-200)"
  g "$stem"
}
g before
run "E hs" E_hs xm-score "$M" "$E7/e1.jobs.jsonl" "$Q/E_hs.jsonl"
run "N hs" N_hs xm-score "$M" "$E7/lb.jsonl" "$Q/N_hs.jsonl"
run "N200 hs" N200_hs xm-score "$M" "$E7/lb200.jsonl" "$Q/N200_hs.jsonl"
g after
cmpn() { nice -n 19 "$PY" -I scratch/q4_nll_compare.py "$1" "$2" > "$Q/cmp_$3.json" 2> "$Q/cmp_$3.err"; log "cmp $3 rc=$?"; }
cmpn "$E7/E_k.jsonl" "$Q/E_hs.jsonl" E_vs_r0k
cmpn "$E7/N_k.jsonl" "$Q/N_hs.jsonl" N_vs_r0k
cmpn "$E7/N200_k.jsonl" "$Q/N200_hs.jsonl" N200_vs_r0k
cmpn "$QS/E1.jsonl" "$Q/E_hs.jsonl" E_vs_llama_iq3s
cmpn "$QS/N.jsonl" "$Q/N_hs.jsonl" N_vs_llama_iq3s
python3 -I - "$Q" > "$Q/cmp.txt" 2>&1 <<'PY'
import json, os, sys
q = sys.argv[1]
for s in ("E_vs_r0k", "N_vs_r0k", "N200_vs_r0k", "E_vs_llama_iq3s", "N_vs_llama_iq3s"):
    try: j = json.load(open(os.path.join(q, "cmp_%s.json" % s)))
    except (OSError, ValueError): print(s, "MISSING"); continue
    if j.get("errors"): print(s, "errors", j["errors"]); continue
    r = j["result"]
    print(s, "items %d pooled %.5f ci95 %.5f..%.5f mean|d| %.4f share>0.05 %.4f" % (r["items"], r["pooled_ratio"], r["pooled_ci95"][0], r["pooled_ci95"][1], r["mean_abs_token_delta"], r["share_tokens_delta_over_0_05"]))
    for g, v in r["groups"].items(): print("   ", g, "items %d ratio %.5f" % (v["items"], v["ratio"]))
PY
log "Q_DONE"
