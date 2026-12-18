#!/usr/bin/env bash
# XB-01 amendment (v3.0.240): Inkling's needle rerun with T44's answer budget. The first HI (queue 2026-12-07f) used
# max_tokens 64: with effort "none" Inkling still writes reasoning first, so 27 of 28 answers were cut at 64 tokens (2
# of them after the key was already in the content; the key was in the content or reasoning in 24). Same server (--no-draft --ctx 205824), tool, cases and keys as HI; only
# --max-tokens 1024 (T44's value; Qwen4's 49 needle answers all ended with "stop" after about 5 tokens, so its 64-token
# budget did not bind). Waits (up to 3 h) until the M2b smoke (q4_17de_smoke.sh) is not running; one GPU job, guard
# before and after; then the XB-01 report again with HI2 (xb01_v2.json / .md).
# usage (from $LAB): (setsid bash scratch/xb01_hi2.sh <package commit> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261207f"; [ -e "$Q/HI2.jsonl" ] && { echo "HI2 exists" >&2; exit 1; }
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}
AST="$LAB/src/astral/target/release/astral"; A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; CK="$MODELS/inkling-native"
CORPUS="$LAB/runs/t17/inputs/corpus.txt"
cd "$LAB" || exit 1
log "HI2 (package $PC): waiting for the M2b smoke"
for _ in $(seq 1 360); do pgrep -f "scratch/q4_17de_smoke\.sh" > /dev/null || break; sleep 30; done
pgrep -f "scratch/q4_17de_smoke\.sh" > /dev/null && { log "HI2: smoke still running"; exit 1; }
case "$(sha256sum "$AST" | cut -c1-8)" in d94cf6f9) ;; *) log "HI2: Inkling main binary changed"; exit 1 ;; esac
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_KV8 ASTRAL_CTX ASTRAL_SPEC_LOG ASTRAL_SAMPLE
guard > "$Q/guard_HI2_before.txt" 2>&1 || { log "guard rc=3 before HI2"; exit 3; }
used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
[ "$used" -lt 1024 ] || { log "HI2 rc=98: GPU busy ($used MiB used)"; exit 1; }
nvidia-smi --query-gpu=timestamp,memory.used --format=csv,noheader,nounits -lms 100 > "$Q/HI2.smi.csv" 2>/dev/null &
S=$!
ASTRAL_REQUEST_LOG="$Q/HI2.reqlog.jsonl" "$AST" serve "$A1" --checkpoint "$CK" --no-draft --ctx 205824 --host 127.0.0.1 --port 8809 > "$Q/HI2.serve.log" 2>&1 &
SP=$!
up=1; for _ in $(seq 1 200); do curl -sf localhost:8809/health > /dev/null && { up=0; break; }; kill -0 $SP 2>/dev/null || break; sleep 2; done
if [ $up = 0 ]; then
  for t in 32768 65536 131072 204800; do
    for cs in single:0.1 single:0.25 single:0.5 single:0.75 single:0.9 vt:0.5 vt:0.9; do
      m=${cs%%:*}; d=${cs#*:}
      key=$((20000 + (t / 1024) * 89 + ${d#0.} * 137 + $([ "$m" = vt ] && echo 5000 || echo 0)))
      timeout 1800 python3 -I scratch/q4_needle.py http://localhost:8809 "$CORPUS" "$t" "$d" "$key" --mode "$m" --effort none --max-tokens 1024 --full "$Q/HI2_${m}_${t}_$d.json" >> "$Q/HI2.jsonl" 2>> "$Q/HI2.err"
    done
  done
  log "HI2: $(python3 -I -c 'import json,sys; r=[json.loads(l) for l in open(sys.argv[1])]; print(len(r), "cases,", sum(x["found"] for x in r), "found,", sum(x["fit_ok"] for x in r), "fit,", sum(x.get("finish") == "stop" for x in r), "finished")' "$Q/HI2.jsonl" 2>&1)"
else log "HI2: server did not come up: $(tail -2 "$Q/HI2.serve.log" | tr '\n' ' ' | cut -c1-300)"; fi
kill $SP 2>/dev/null; wait $SP 2>/dev/null; kill $S 2>/dev/null; wait $S 2>/dev/null
log "HI2 peak $(cut -d, -f2 "$Q/HI2.smi.csv" | sort -n | tail -1) MiB"
guard > "$Q/guard_HI2_after.txt" 2>&1 || { log "guard rc=3 after HI2"; exit 3; }
python3 -I scratch/xb01_report.py "$Q" "$LAB/runs/queue_20261207e/H_k.jsonl" "$Q/xb01_v2" "$Q/HI2.jsonl" > "$Q/report_v2.txt" 2>&1
log "report v2: $(tail -1 "$Q/report_v2.txt")"
log "HI2_DONE"
