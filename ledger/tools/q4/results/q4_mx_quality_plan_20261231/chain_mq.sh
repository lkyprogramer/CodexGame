#!/usr/bin/env bash
# rules_mq.txt, part 2, a queue item after MX: 5 new passes of A, one look, 5 more passes of M.
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
cd "$LAB" || exit 1; O=runs/q4/conc; T=$O/mq.status; st() { echo "$(date -u +%FT%TZ) $*" >> $T; }
[ "$(cat runs/q4/.gpu-maintenance/owner)" = r29 ] || { st "not mine"; exit 1; }
B=$LAB/runs/q4/bin/astral-q4-1ddc96f8; X=$HOME/taskbench/runs; TB=scratch/taskbench
mrg() { python3 -IB $TB/tb_preflight.py real $TB/v2.json "$1" 1 2 3 4 5 > "$1/preflight.txt" 2>&1; st "$(basename "$1") preflight rc $? $(tail -1 "$1/preflight.txt" | cut -c1-200)"
  venv-q4/bin/python -B $TB/tb_merge.py "$1" "$HOME/qwen4-prod/gateway" scratch/q4tok/tokenizer.json "$1/merged.jsonl" > "$1/merge.txt" 2>&1 && [ "$(wc -l < "$1/merged.jsonl")" = 275 ] || { st "$1 merge failed"; exit 1; }; }
run() { RUNSH=$2 BIN=$B LEASE=r29 bash scratch/conc/v2_live_rs.sh "$X/$1" "1 2 3 4 5" > "$X/$1.log" 2>&1; r=$?; st "$1 rc $r"; [ $r = 3 ] && exit 3; [ $r = 0 ] || exit 1; mrg "$X/$1"; }
[ -s $X/r29_mx/runs.jsonl ] && grep -q CALIB_DONE $X/r29_mx/STATUS || { st "M's first passes are not complete"; exit 1; }
mrg $X/r29_mx
run r29_mqa $LAB/runs/q4/r29/run.preset3.sh
python3 -IB scratch/conc/mq_cmp.py $X/r29_mx/merged.jsonl $X/r29_mqa/merged.jsonl > $O/mq_look.txt 2>&1; r=$?; st "look rc $r (0 go on, 4 stop)"
[ $r = 4 ] && { st MQ_DONE; exit 0; }; [ $r = 0 ] || exit 1
run r29_mx2 $LAB/$O/mx.run.sh
python3 -IB scratch/conc/mq_cmp.py $X/r29_mx/merged.jsonl,$X/r29_mx2/merged.jsonl $X/r29_mqa/merged.jsonl > $O/mq_final.txt 2>&1; st "final rc $?"
st MQ_DONE
