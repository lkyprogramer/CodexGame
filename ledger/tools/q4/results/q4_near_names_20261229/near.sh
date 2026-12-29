#!/usr/bin/env bash
# r29 step 4 (rules_near.txt). usage: near.sh <out dir> <binary>
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
cd "$LAB" || exit 1
Q=$LAB/runs/q4/r29/$1; F=$2; [ -e "$Q" ] && exit 1; mkdir -p "$Q"; P=$HOME/qwen4-prod; M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
[ "$(systemctl is-active openclaw-qwen38-next.service)" = inactive ] || { log "production is not stopped"; exit 1; }
python3 -IB $LAB/runs/q4/r29/nearnames.py selftest > "$Q/build.txt" 2>&1 && python3 -IB $LAB/runs/q4/r29/nearnames.py build --out "$Q/items.jsonl" >> "$Q/build.txt" 2>&1 || { log "build failed"; exit 1; }
grep -q 38905ac34de7d673 "$Q/build.txt" || { log "other items"; exit 1; }
sed -e 's#^export ASTRAL_REQUEST_LOG=.*#export ASTRAL_REQUEST_LOG="$QLOG"#' -e 's#--port 18343#--port 18355#' -e 's#^exec "$P/bin/astral" #exec "$QBIN" #' "$P/run.sh" > "$Q/run_A.sh"
grep -q 'port 18355' "$Q/run_A.sh" && grep -q 'exec "$QBIN"' "$Q/run_A.sh" || { log "run.sh not as expected"; exit 1; }
sed 's/--max-tokens 3000/--max-tokens 16000/' scratch/n24/eval2.sh > "$Q/eval2_think.sh"
for v in $(compgen -v ASTRAL_); do unset "$v"; done
SP=; down() { [ -n "$SP" ] && { kill -TERM -- -$SP; kill -TERM $SP; wait $SP; } 2> /dev/null; SP=; }; trap down EXIT
for a in R0 A E; do
  for _ in $(seq 60); do [ "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)" -lt 1024 ] && break; sleep 2; done
  guard > "$Q/guard_$a.txt" 2>&1 || { log "guard rc=3 before $a: STOP"; exit 3; }
  x=(); [ $a = E ] && x=(ASTRAL_Q4_EXPERTS_GGUF="$IQ")
  if [ $a = A ]; then QLOG=$Q/reqlog_$a.jsonl QBIN=$F setsid bash "$Q/run_A.sh" > "$Q/serve_$a.log" 2>&1 &
  else env ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_REQUEST_LOG="$Q/reqlog_$a.jsonl" "${x[@]}" setsid "$F" serve-qwen4 "$M" --no-draft --ctx 40960 --tmax 4096 --port 18355 > "$Q/serve_$a.log" 2>&1 & fi
  SP=$!; ok=; for _ in $(seq 300); do curl -sf -m 3 http://127.0.0.1:18355/health > /dev/null && ok=1 && break; kill -0 $SP 2> /dev/null || break; sleep 2; done
  [ -n "$ok" ] || { log "$a did not come up: $(tail -2 "$Q/serve_$a.log" | tr '\n' ' ' | cut -c1-300)"; exit 1; }
  for r in 1 2 3; do bash scratch/n24/eval2.sh "$Q/items.jsonl" http://127.0.0.1:18355 "$Q/ev_$a.$r" nothink $r > "$Q/ev_$a.$r.txt" 2>&1; log "$a.$r rc=$?: $(tail -1 "$Q/ev_$a.$r.txt" | cut -c1-200)"; done
  [ $a = E ] || for r in 1 2; do bash "$Q/eval2_think.sh" "$Q/items.jsonl" http://127.0.0.1:18355 "$Q/ev_${a}t.$r" think $r > "$Q/ev_${a}t.$r.txt" 2>&1; log "${a}t.$r rc=$?: $(tail -1 "$Q/ev_${a}t.$r.txt" | cut -c1-200)"; done
  down; sleep 5
done
guard > "$Q/guard_after.txt" 2>&1 || log "guard rc=3 after"
python3 -IB runs/q4/r29/near_sum.py "$Q" > "$Q/verdict.txt" 2>&1; log "verdict rc=$?"; log NEAR_DONE
