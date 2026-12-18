#!/usr/bin/env bash
# Queue 2026-12-07e: Q4-17 M2a (v3.0.236; contract in docs/07_tasks.md, Q4-17 card, "M2a 合同"). Every gate is checked
# by tools/q4/q4_17_m2a_check.py from what this queue writes; nothing here decides.
# F = fork 3f825885 (binary sha256 c8155032...; built by D0b), D = astral-q4-345c1629 (the default binary, Q4-14e).
# Arms (F unless named; all ASTRAL_P1_PREFILL=all): b as released (BF16 dense, f16 K / V), q ASTRAL_Q4_DENSE=q8,
# k q8 + ASTRAL_Q4_KV=fp8. Inputs: queue 2026-12-07a's a1 a2 a3 l ids; Q4-14d's E1 jobs (283); T17's corpus in Qwen4
# ids (runs/q4/longdoc_t17, longdoc_t17b), each checked against the contract's sha256 before anything runs.
#   K  F selftest
#   C  a1 a2 a3 l: qwen4-spec (DFlash2) --n 192, arm b on F and on D
#   E  xm-score, E1 283 jobs: b q k
#   N  xm-score, T17 bins: b on 8,192 / 16,384 / 32,768; q and k on 8,192 ... 126,976; k on 200,704 (report only)
#   R  qwen4-gpu --dump-layers <10 QSA layers> --kept-only on doc_131072: q k; recall k vs q (q4_kept_recall.py)
#   L  qwen4-spec <M> none --n 256, arm k, doc_<L> for L 32,768 / 65,536 / 131,072 / 204,800, capacity L + 2,048
#   H  serve-qwen4 --no-draft, q4_needle.py: k at ctx 206,848 (single x 4 tiers x 5 depths, vt x 4 tiers x 2 depths);
#      q at ctx 133,120 (the tiers up to 131,072)
# One GPU job at a time; guard before and after each (exit 3 stops the queue); nvidia-smi memory every 100 ms.
# usage (from $LAB): (setsid bash scratch/q4_17_m2a_queue.sh <package commit> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261207e"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}
FC=3f825885b8ff689ab11af2644417a86cfaf25f20; FSHA=c8155032aa0f8e037f5446035cda8c84f826b917518b60bcf257c3b4050b75af
DSHA=cc4bf9b9d0bdd9de1a73055aae8d841578c6e37a69aab0c1fa5aa53ed8f3899f
F="$LAB/runs/q4/bin/astral-q4-3f825885"; D="$LAB/runs/q4/bin/astral-q4-345c1629"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; DR="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
LD="$LAB/runs/q4/longdoc_t17"; LD2="$LAB/runs/q4/longdoc_t17b"; CORPUS="$LAB/runs/t17/inputs/corpus.txt"
PY="$LAB/venv/bin/python"; QSA=3,7,11,15,19,23,27,31,35,39
cd "$LAB" || exit 1
log "package $PC; F $FC; D 345c1629"
sha() { sha256sum "$1" | cut -d' ' -f1; }
[ "$(sha "$F")" = "$FSHA" ] && [ "$(sha "$D")" = "$DSHA" ] || { log "binary sha256 mismatch"; exit 1; }
[ "$(sha "$CORPUS")" = a6c0dc46e135dec3e37d2367737a5a8294d4816b0a6548d8ac2a08fa6472d191 ] \
  && [ "$(sha "$LD/doc_131072.ids")" = 2778e85b21bb0628d67ae313531cd2a53b828dd276d40c2b279045c4c2f73e37 ] \
  && [ "$(sha "$LD/doc_204800.ids")" = d2a9fc16bab3bdbe4e6053ac0f9a64fbc33804d425244288fc1932d74e91ea4a ] \
  && [ "$(sha "$LD/lb_jobs.jsonl")" = 906b4db0e0a0bf4f1abbe8162fc57d6d2261cc0bd9f4497ec79bcd7ff5ca7b5d ] \
  && [ "$(sha "$LD2/doc_32768.ids")" = f48406dd516f836a3a7725dc0be5cb5b99ff5550e7ca66b4fa72ea8d540203f3 ] \
  && [ "$(sha "$LD2/doc_65536.ids")" = 01ca119ef36edb1b0fc2bb1c53c7cbef4c9268c61bf0b86f619dfe2b7bf4c8d5 ] \
  && [ "$(sha "$LD2/lb_jobs.jsonl")" = 0c0cac73e3e98ae2d77e16cc1adacb766aedc74c528ac10faf987ebe46d5bf31 ] \
  || { log "input sha256 mismatch"; exit 1; }
Q7A="$LAB/runs/queue_20261207a"; E1J="$LAB/runs/queue_20261206r/e1.jobs.jsonl"
for p in a1 a2 a3 l; do cp "$Q7A/$p.ids" "$Q/$p.ids" || { log "ids copy failed"; exit 1; }; done
cp "$E1J" "$Q/e1.jobs.jsonl" && [ "$(wc -l < "$Q/e1.jobs.jsonl")" -eq 283 ] || { log "E1 jobs missing"; exit 1; }
cp "$LD/doc_131072.ids" "$LD/doc_204800.ids" "$LD2/doc_32768.ids" "$LD2/doc_65536.ids" "$Q/" || { log "doc copy failed"; exit 1; }
python3 -I -c 'import json,sys
for l in open(sys.argv[1]):
    if l.strip() and json.loads(l)["first"] <= 32768: sys.stdout.write(l)' "$LD/lb_jobs.jsonl" > "$Q/lb32.jsonl"
cp "$LD/lb_jobs.jsonl" "$Q/lb.jsonl"; cp "$LD2/lb_jobs.jsonl" "$Q/lb200.jsonl"
{ [ "$(wc -l < "$Q/lb32.jsonl")" -eq 3 ] && [ "$(wc -l < "$Q/lb.jsonl")" -eq 5 ] && [ "$(wc -l < "$Q/lb200.jsonl")" -eq 1 ]; } || { log "lb jobs: wrong counts"; exit 1; }
sha256sum "$F" "$D" "$Q"/*.ids "$Q"/*.jsonl > "$Q/inputs.sha256"
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX ASTRAL_Q4_DENSE_KEEP
export ASTRAL_Q4_PROFILE=P0 XM_ENGINE=astral XM_MODEL=qwen4-35b-a3b/radixark-nvfp4 XM_PROFILE=qwen4/astral/P0 XM_MODEL_ID=qwen4-35b-a3b/radixark-nvfp4 \
  XM_ENGINE_COMMIT="$FC" XM_BINARY_SHA256="$FSHA" \
  XM_ASSET_SHA256=b3251d9a02dbf8b02fafffc9debc92ee461a46841d4d5330f7834834cdd9aedf \
  XM_TOKENIZER_SHA256=acfb8b5f1aefe5b6705cb33f4bd82e0525efcd6c26658f26a15397696983262e
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
armenv() { case $1 in q) echo "ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8" ;; k) echo "ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8" ;;
                      *) echo "ASTRAL_P1_PREFILL=all" ;; esac; }
busy() { local used; used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -ge 1024 ] && { log "$1 rc=98: GPU busy ($used MiB used)"; return 0; }; return 1; }
run() {  # tag, stem, arm, binary, astral words...
  local tag=$1 stem=$2 arm=$3 bin=$4 S c; shift 4
  busy "$tag" && return
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  env $(armenv "$arm") timeout 5400 "$bin" "$@" > "$Q/$stem.log" 2>&1; c=$?
  kill $S 2>/dev/null; wait $S 2>/dev/null
  echo "$c" > "$Q/$stem.rc"
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(tail -1 "$Q/$stem.log" | cut -c1-200)"
  g "$stem"
}
g before
run "K selftest" K_selftest - "$F" selftest
for p in a1 a2 a3 l; do
  run "C $p F" "C_${p}_F" b "$F" qwen4-spec "$M" "$DR" "$Q/C_${p}_F" --n 192 @"$Q/$p.ids"
  run "C $p D" "C_${p}_D" b "$D" qwen4-spec "$M" "$DR" "$Q/C_${p}_D" --n 192 @"$Q/$p.ids"
done
for a in b q k; do run "E $a" "E_$a" "$a" "$F" xm-score "$M" "$Q/e1.jobs.jsonl" "$Q/E_$a.jsonl"; done
run "N b" N_b b "$F" xm-score "$M" "$Q/lb32.jsonl" "$Q/N_b.jsonl"
for a in q k; do run "N $a" "N_$a" "$a" "$F" xm-score "$M" "$Q/lb.jsonl" "$Q/N_$a.jsonl"; done
run "N200 k" N200_k k "$F" xm-score "$M" "$Q/lb200.jsonl" "$Q/N200_k.jsonl"
for a in q k; do run "R $a" "R_$a" "$a" "$F" qwen4-gpu "$M" "$Q/R_$a" --capacity 131072 --dump-layers "$QSA" --kept-only @"$Q/doc_131072.ids"; done
nice -n 19 "$PY" -I scratch/q4_kept_recall.py "$Q/R_q" "$Q/R_k" "$QSA" > "$Q/recall_k_vs_q.json" 2> "$Q/recall_k_vs_q.err"; echo $? > "$Q/recall.rc"
log "recall rc=$(cat "$Q/recall.rc")"
for L in 32768 65536 131072 204800; do
  run "L $L k" "L_${L}_k" k "$F" qwen4-spec "$M" none "$Q/L_${L}_k" --n 256 --capacity $((L + 2048)) @"$Q/doc_$L.ids"
done
needle() {  # arm, ctx, cases ("mode:tokens:depth ...")
  local a=$1 ctx=$2 S SP up cs m t d key
  busy "H $a" && return
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 200 > "$Q/H_$a.mem" 2>/dev/null &
  S=$!
  env $(armenv "$a") "$F" serve-qwen4 "$M" --no-draft --ctx "$ctx" --port 8793 > "$Q/H_$a.serve.log" 2>&1 &
  SP=$!
  up=1; for _ in $(seq 1 150); do curl -sf localhost:8793/health > /dev/null && { up=0; break; }; kill -0 $SP 2>/dev/null || break; sleep 2; done
  if [ $up = 0 ]; then
    for cs in $3; do
      m=${cs%%:*}; t=${cs#*:}; d=${t#*:}; t=${t%%:*}
      key=$((20000 + (t / 1024) * 89 + ${d#0.} * 137 + $([ "$m" = vt ] && echo 5000 || echo 0)))
      timeout 1800 python3 -I scratch/q4_needle.py http://localhost:8793 "$CORPUS" "$t" "$d" "$key" --mode "$m" --full "$Q/H_${a}_${m}_${t}_$d.json" >> "$Q/H_$a.jsonl" 2>> "$Q/H_$a.err"
    done
    log "H $a: $(python3 -I -c 'import json,sys; r=[json.loads(l) for l in open(sys.argv[1])]; print(len(r), "cases,", sum(x["found"] for x in r), "found,", sum(x["fit_ok"] for x in r), "fit")' "$Q/H_$a.jsonl" 2>&1)"
  else log "H $a: server did not come up: $(tail -2 "$Q/H_$a.serve.log" | tr '\n' ' ')"; fi
  kill $SP 2>/dev/null; wait $SP 2>/dev/null; kill $S 2>/dev/null; wait $S 2>/dev/null
  log "H $a peak $(sort -n "$Q/H_$a.mem" | tail -1) MiB"
  g "H_$a"
}
cases() { local m t d out=""; for t in $1; do for m in single vt; do for d in $([ $m = single ] && echo "0.1 0.25 0.5 0.75 0.9" || echo "0.5 0.9"); do out="$out $m:$t:$d"; done; done; done; echo "$out"; }
needle k 206848 "$(cases "32768 65536 131072 204800")"
needle q 133120 "$(cases "32768 65536 131072")"
g after
log "QUEUE_DONE"
