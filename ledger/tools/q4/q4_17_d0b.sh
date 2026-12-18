#!/usr/bin/env bash
# Q4-17 M2a D0b exploration (no verdict; v3.0.236): the numbers the M2a contract's quality thresholds are set from.
# Arms (all ASTRAL_P1_PREFILL=all): b as released, q ASTRAL_Q4_DENSE=q8, k q8 + ASTRAL_Q4_KV=fp8. Input: the T17 corpus
# (Inkling's T17 / T44 text) in Qwen4 ids (runs/q4/longdoc_t17, q4_longdoc.py).
# Waits for the Q4-17b smoke (SMOKE_DONE), prechecks F (q4_precheck.sh, fmt and clippy must exit 0), builds it (nice,
# non-timed), then one GPU job at a time, guard before and after each:
#   R  qwen4-gpu --dump-layers <10 QSA layers> --kept-only on the first 32,768 ids; b, q, k
#   N  xm-score on lb_jobs' bins 8,192 / 16,384 / 32,768 (4,096 scored tokens after each prefix); b, q, k
#   H  serve-qwen4 --no-draft --ctx 34816, q4_needle.py at 32,768 tokens: single (neutral) at depths 0.1 / 0.5 / 0.9
#      and vt at 0.5 / 0.9; arms k and q
# then (CPU) recall q vs b, k vs q, k vs b (q4_kept_recall.py) and NLL ratios (q4_nll_compare.py); kept dumps deleted.
# usage (from $LAB): (setsid bash scratch/q4_17_d0b.sh <package commit> <F commit, full> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/q417_d0b"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; QS="$LAB/runs/q4/q417bc_smoke"; LD="$LAB/runs/q4/longdoc_t17"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; PY="$LAB/venv/bin/python"; CORPUS="$LAB/runs/t17/inputs/corpus.txt"
QSA=3,7,11,15,19,23,27,31,35,39
cd "$LAB" || exit 1
log "package $PC; F $FC; waiting for the Q4-17b smoke"
for _ in $(seq 1 360); do grep -q "SMOKE_DONE" "$QS/STATUS" 2>/dev/null && break; sleep 30; done
grep -q "SMOKE_DONE" "$QS/STATUS" 2>/dev/null || { log "no SMOKE_DONE"; exit 1; }
bash scratch/q4_precheck.sh "$LAB/scratch/q4r_17d.bundle" "$FC" "$Q/pre" > "$Q/precheck.out" 2>&1
grep -q "^fmt=0" "$Q/pre/precheck.txt" && grep -q "^clippy=0" "$Q/pre/precheck.txt" || { log "precheck failed: $(tr '\n' ' ' < "$Q/pre/precheck.txt")"; exit 1; }
log "precheck $(tr '\n' ' ' < "$Q/pre/precheck.txt")"
(
  export CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" \
         CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
  cd src/q4m0 && [ "$(git rev-parse HEAD)" = "$FC" ] && nice -n 19 cargo build --release -j 2 -p astral-cli > "$Q/build.log" 2>&1 \
    && cp -p "$CARGO_TARGET_DIR/release/astral" "$F"
) || { log "build failed (build.log)"; exit 1; }
log "built $(sha256sum "$F" | cut -c1-16)"
tr ' ' '\n' < "$LD/doc_131072.ids" | awk 'NF' | head -n 32768 | tr '\n' ' ' > "$Q/doc_32768.ids"
[ "$(wc -w < "$Q/doc_32768.ids")" -eq 32768 ] || { log "doc_32768.ids has the wrong length"; exit 1; }
python3 -I -c 'import json,sys
for l in open(sys.argv[1]):
    if l.strip() and json.loads(l)["first"] <= 32768: sys.stdout.write(l)' "$LD/lb_jobs.jsonl" > "$Q/lb32.jsonl"
[ "$(wc -l < "$Q/lb32.jsonl")" -eq 3 ] || { log "lb32.jsonl: want 3 jobs"; exit 1; }
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX ASTRAL_Q4_DENSE_KEEP
export ASTRAL_Q4_PROFILE=P0 XM_ENGINE=astral XM_MODEL=qwen4-35b-a3b/radixark-nvfp4 XM_PROFILE=qwen4/astral/P0 XM_MODEL_ID=qwen4-35b-a3b/radixark-nvfp4 \
  XM_ENGINE_COMMIT="$FC" XM_BINARY_SHA256="$(sha256sum "$F" | cut -d" " -f1)" \
  XM_ASSET_SHA256=b3251d9a02dbf8b02fafffc9debc92ee461a46841d4d5330f7834834cdd9aedf \
  XM_TOKENIZER_SHA256=acfb8b5f1aefe5b6705cb33f4bd82e0525efcd6c26658f26a15397696983262e
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
armenv() { case $1 in b) echo "ASTRAL_P1_PREFILL=all" ;; q) echo "ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8" ;;
                      k) echo "ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8" ;; esac; }
run() {  # tag, stem, arm, astral words...
  local tag=$1 stem=$2 arm=$3 used S c; shift 3
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return; }
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  env $(armenv "$arm") timeout 3600 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(tail -1 "$Q/$stem.log" | cut -c1-160)"
  g "$stem"
}
g before
for a in b q k; do run "R $a" "R_$a" "$a" qwen4-gpu "$M" "$Q/R_$a" --capacity 32768 --dump-layers "$QSA" --kept-only @"$Q/doc_32768.ids"; done
for a in b q k; do run "N $a" "N_$a" "$a" xm-score "$M" "$Q/lb32.jsonl" "$Q/N_$a.jsonl"; done
for a in k q; do
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "H $a rc=98: GPU busy ($used MiB used)"; continue; }
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 200 > "$Q/H_$a.mem" 2>/dev/null &
  S=$!
  env $(armenv "$a") "$F" serve-qwen4 "$M" --no-draft --ctx 34816 --port 8792 > "$Q/H_$a.serve.log" 2>&1 &
  SP=$!
  up=1; for _ in $(seq 1 150); do curl -sf localhost:8792/health > /dev/null && { up=0; break; }; kill -0 $SP 2>/dev/null || break; sleep 2; done
  if [ $up = 0 ]; then
    for cd in single:0.1 single:0.5 single:0.9 vt:0.5 vt:0.9; do
      m=${cd%%:*}; d=${cd#*:}; key=$((20000 + 32 * 89 + ${d#0.} * 137 + $([ "$m" = vt ] && echo 5000 || echo 0)))
      timeout 900 python3 -I scratch/q4_needle.py http://localhost:8792 "$CORPUS" 32768 "$d" "$key" --mode "$m" --full "$Q/H_${a}_${m}_$d.json" >> "$Q/H_$a.jsonl" 2>> "$Q/H_$a.err"
    done
    log "H $a: $(python3 -I -c 'import json,sys; r=[json.loads(l) for l in open(sys.argv[1])]; print(len(r), "cases,", sum(x["found"] for x in r), "found,", sum(x["fit_ok"] for x in r), "fit")' "$Q/H_$a.jsonl" 2>&1)"
  else log "H $a: server did not come up: $(tail -2 "$Q/H_$a.serve.log" | tr '\n' ' ')"; fi
  kill $SP 2>/dev/null; wait $SP 2>/dev/null; kill $S 2>/dev/null; wait $S 2>/dev/null
  log "H $a peak $(sort -n "$Q/H_$a.mem" | tail -1) MiB"
  g "H_$a"
done
g after
for p in "b q" "q k" "b k"; do set -- $p
  nice -n 19 "$PY" -I scratch/q4_kept_recall.py "$Q/R_$1" "$Q/R_$2" "$QSA" > "$Q/recall_$2_vs_$1.json" 2> "$Q/recall_$2_vs_$1.err"
  log "recall $2 vs $1 rc=$?: $(python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); print("min layer mean %.4f" % d["min_layer_mean"], {k: round(v["mean"], 4) for k, v in d["layers"].items()})' "$Q/recall_$2_vs_$1.json" 2>&1 | cut -c1-300)"
  python3 -I scratch/q4_nll_compare.py "$Q/N_$1.jsonl" "$Q/N_$2.jsonl" > "$Q/nll_$2_vs_$1.json" 2>&1
  log "nll $2 vs $1 rc=$?: $(python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1]))["result"]; print("pooled %.5f" % d["pooled_ratio"], {k: round(v["ratio"], 5) for k, v in d["groups"].items()})' "$Q/nll_$2_vs_$1.json" 2>&1 | cut -c1-300)"
done
rm -f "$Q"/R_?.L*.kept.u32
log "D0B_DONE"
