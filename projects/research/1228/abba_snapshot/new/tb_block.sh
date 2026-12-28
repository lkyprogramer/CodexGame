#!/usr/bin/env bash
# Task bench: one block of attempts, one after the other, against the engine behind port 18345 (production stays up) or ENGINE_PORT.
# usage: tb_block.sh <out dir> <arm> <thinking> <reps, e.g. "1 2 3"> <task ...>       a name like s02-... or t01-... is a G3 task, the rest are in ~/taskbench/tasks
# Order: all tasks of repetition 1, then 2, ...; the G3 tasks are graded at the end of the block.
set -u
OUT=$1 ARM=$2 THINK=$3 REPS=$4; shift 4
EP=${ENGINE_PORT:-18345}; G=$HOME/glimmer/g3; L=$HOME/inkling-lab-v3; B=$L/scratch/taskbench; T=$HOME/taskbench/tasks
mkdir -p "$OUT/sock" "$OUT/$ARM"; OUT=$(readlink -f "$OUT"); O=$OUT/$ARM/serve.$(date +%m%d%H%M%S); mkdir -p "$O"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$OUT/STATUS"; }
[ "$ARM" = qwen ] || { log "g3.py knows only the arm qwen; name the run by its out dir"; exit 1; }
curl -sf -m 3 "http://127.0.0.1:$EP/ready" > /dev/null || { log "engine on $EP not ready"; exit 1; }
curl -sf -m 2 http://127.0.0.1:18344/health > /dev/null && { log "port 18344 is taken"; exit 1; }
python3 -I -B "$BENCH_GATEWAY" serve --listen 18344 --upstream "$EP" --dir "$O/capture" > "$O/gateway.txt" 2>&1 < /dev/null & GW=$!
python3 -I "$G/bin/relay.py" unix "$OUT/sock/s" 18344 > "$O/relay.txt" 2>&1 < /dev/null & RL=$!
trap 'kill $RL $GW 2>/dev/null' EXIT
for _ in $(seq 60); do curl -sf -m 2 http://127.0.0.1:18344/health > /dev/null && [ -S "$OUT/sock/s" ] && break; sleep 0.25; done
log "block $ARM $THINK reps [$REPS] tasks $#"
for r in $REPS; do for t in "$@"; do
  printf '%s %s %s\n' "$t" "$THINK" "$r" > "$OUT/trial.next" && mv "$OUT/trial.next" "$OUT/trial" || exit 1
  x=$t.$THINK.r$r; [ -e "$OUT/$ARM/$x/out.txt" ] && { log "skip $x"; continue; }
  curl -sf -m 5 "http://127.0.0.1:$EP/ready" > /dev/null || { log "engine gone before $x: STOP"; exit 1; }
  if [ -d "$T/$t" ]; then log "$(python3 -B "$B/tb_run.py" run "$ARM" "$T/$t" "$r" "$THINK" "$OUT" 2>&1 | tail -1)"
  else p=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$G/index.json" "$t") || { log "no task $t"; exit 1; }
    python3 -I "$G/bin/g3.py" run "$ARM" "$p" "$r" "$THINK" "$OUT" >> "$O/run.out" 2>&1; log "$x $(tail -1 "$OUT/runs.jsonl" | cut -c1-200)"; fi
done; done
kill $RL $GW 2>/dev/null; trap - EXIT; log "attempts done, grading the G3 tasks"
for r in $REPS; do for t in "$@"; do [ -d "$OUT/$ARM/$t.$THINK.r$r/w" ] && [ ! -d "$T/$t" ] && echo "$OUT/$ARM/$t.$THINK.r$r"; done; done | xargs -r -P 3 -I{} python3 -I "$G/bin/g3.py" grade {} >> "$O/grade.out" 2>&1
log BLOCK_DONE
