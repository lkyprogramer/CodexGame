#!/usr/bin/env bash
# rules_mq.txt, part 1: near names, A = the present experts, M = the mix; development and held-out set. usage: near_mx.sh <binary> <run file of M>
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
cd "$LAB" || exit 1; O=$LAB/runs/q4/conc/near_mx; F=$(realpath -e "$1") && RM=$(realpath -e "$2") || exit 1; [ -e "$O" ] && exit 1; mkdir -p "$O"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$O/STATUS"; }
[ "$(cat runs/q4/.gpu-maintenance/owner)" = r29 ] && [ "$(systemctl is-active openclaw-qwen38-next.service)" = inactive ] || { log "not mine or production runs"; exit 1; }
N=runs/q4/r29/nearnames.py; python3 -IB $N selftest > "$O/build.txt" 2>&1 || { log "selftest failed"; exit 1; }
for s in dev held; do mkdir "$O/$s"; x=(); [ $s = held ] && x=(--heldout); python3 -IB $N build --out "$O/$s/items.jsonl" "${x[@]}" >> "$O/build.txt" 2>&1 || { log "build $s failed"; exit 1; }; done
grep -q 38905ac34de7d673 "$O/build.txt" || { log "other items"; exit 1; }
for a in A M; do
  r=$LAB/runs/q4/r29/run.preset3.sh; [ $a = M ] && r=$RM
  sed -e 's#^export ASTRAL_REQUEST_LOG=.*#export ASTRAL_REQUEST_LOG="$QLOG"#' -e 's#--port 18343#--port 18355#' -e 's#^exec "$P/bin/astral" #exec "$QBIN" #' "$r" > "$O/run_$a.sh"
  [ "$(diff "$r" "$O/run_$a.sh" | grep -c '^>')" = 2 ] && grep -q 'port 18355' "$O/run_$a.sh" && grep -q 'exec "$QBIN"' "$O/run_$a.sh" || { log "run file $a not as expected"; exit 1; }
done
sed 's/--max-tokens 3000/--max-tokens 16000/' scratch/n24/eval2.sh > "$O/eval2_think.sh"
for v in $(compgen -v ASTRAL_); do unset "$v"; done
SP=; down() { [ -n "$SP" ] && { kill -TERM -- -$SP; kill -TERM $SP; wait $SP; } 2> /dev/null; SP=; }; trap down EXIT
for a in A M; do
  for _ in $(seq 60); do [ "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)" -lt 1024 ] && break; sleep 2; done
  guard > "$O/guard_$a.txt" 2>&1 || { log "guard rc=3 before $a: STOP"; exit 3; }
  QLOG=$O/reqlog_$a.jsonl QBIN=$F setsid bash "$O/run_$a.sh" > "$O/serve_$a.log" 2>&1 & SP=$!
  ok=; for _ in $(seq 150); do curl -sf -m 3 http://127.0.0.1:18355/ready > /dev/null && ok=1 && break; kill -0 $SP 2> /dev/null || break; sleep 2; done
  [ -n "$ok" ] || { log "$a did not come up"; exit 1; }
  for s in dev held; do
    for r in 1 2 3 4 5; do bash scratch/n24/eval2.sh "$O/$s/items.jsonl" http://127.0.0.1:18355 "$O/$s/ev_$a.$r" nothink $r > "$O/$s/ev_$a.$r.txt" 2>&1; log "$s $a.$r rc=$?"; done
    for r in 1 2 3; do bash "$O/eval2_think.sh" "$O/$s/items.jsonl" http://127.0.0.1:18355 "$O/$s/ev_${a}t.$r" think $r > "$O/$s/ev_${a}t.$r.txt" 2>&1; log "$s ${a}t.$r rc=$?"; done
  done
  down; sleep 5
done
guard > "$O/guard_after.txt" 2>&1 || { log "guard rc=3 after: STOP"; exit 3; }
python3 -IB scratch/conc/near_mx_sum.py "$O" > "$O/verdict.txt" 2>&1; log "verdict rc=$?"; log NEAR_DONE
