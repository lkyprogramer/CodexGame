#!/usr/bin/env bash
# Run only with the exclusive window wrapper, after all the v1 hashes match.
set -euo pipefail
export WINDOW="$Q" TASK_NAMES="$Q/names.txt"
TOK="$LAB/models/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac/tokenizer-compat/tokenizer.json"
mapfile -t TASKS < "$TASK_NAMES"
test "${#TASKS[@]}" = 55
for key in "$@"; do
    mode=${key%_*}
    arm=${key#*_}
    case "${arm:0:1}" in
        A) BIN="$Q/baseline" ;;
        B) BIN="$Q/current" ;;
        C) BIN="$Q/candidate" ;;
        *) exit 2 ;;
    esac
    rep=${arm:1:1}
    out="$HOME/taskbench/runs/${TAG}_$key"
    test ! -e "$out"
    export PAIR_TRIAL="$out/trial" BIN
    case "$mode" in
        default) export BENCH_GATEWAY="$P/gateway/capture_gw.py" ;;
        paired) export BENCH_GATEWAY="$Q/pair_gateway.py" ;;
        *) exit 2 ;;
    esac
    test -x "$BIN"
    idle "before_$key"
    python3 -IB "$Q/check.py" "$Q"
    curl -sf --max-time 5 -o /dev/null http://127.0.0.1:4873/react
    stamp "start $key"
    bash "$Q/run_v1.sh" "$out" "$rep" "${TASKS[@]}" > "$Q/$key.log" 2>&1
    grep -q BLOCK_DONE "$out/STATUS"
    grep -q CALIB_DONE "$out/STATUS"
    grep -q "block qwen high .* tasks 55" "$out/STATUS"
    if grep -q 'guard rc=3' "$out/STATUS"; then exit 3; fi
    idle "after_$key"
    "$LAB/venv-q4/bin/python" -B scratch/taskbench/tb_merge.py "$out" scratch/v2 "$TOK" "$out/merged.jsonl" > "$Q/$key.merge" 2>&1
    python3 -IB "$Q/publish/inspect_arm.py" "$out" "$Q" "$key" "$LAB/scratch/v2" > "$Q/$key.check"
    grep -E 'server up|block qwen high|BLOCK_DONE|CALIB_DONE' "$out/STATUS" >> "$Q/publish/live-steps.txt"
    stamp "finished $key $(tail -1 "$Q/$key.check")"
done
