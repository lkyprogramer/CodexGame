#!/usr/bin/env bash
# v3.0.481 G0 gate: the 11-step real-client HTTP gate with the capture gateway in front of the production binary (lab ports)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1; cd "$LAB" || exit 1
C=scratch/cap; O="$LAB/runs/q4/cap481"; [ -e "$O" ] && exit 1; mkdir -p "$O"; RL="$HOME/qwen4-prod/logs/requests.jsonl"
sed 's#port\\ 18344#port\\ 1834[45]#' scratch/hp/hp_stop.sh > $C/hp_stop.sh; grep -q '1834\[45\]' $C/hp_stop.sh || { echo "hp_stop sed" > "$O/WRAP.txt"; exit 1; }
sed -e 's#scratch/hp/hp_stop.sh#scratch/cap/hp_stop.sh#' -e 's#^log "steps done"#python3 -IB scratch/cap/cap_lat.py > "$O/latency.txt" 2>\&1; log "steps done"#' scratch/sched/q4_sched_http.sh > $C/gate_http.sh
grep -q cap_lat $C/gate_http.sh || { echo "gate sed" > "$O/WRAP.txt"; exit 1; }
python3 -B $C/test_capture_gw.py > "$O/tests.txt" 2>&1 || { echo "tests failed" > "$O/WRAP.txt"; exit 1; }
for _ in $(seq 30); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 30; done
[ "$idle" -ge 120 ] || { echo "busy" > "$O/WRAP.txt"; exit 1; }
echo "$(date +%T) idle ${idle}s" > "$O/WRAP.txt"
PI_WRAP=pi-pa bash $C/gate_http.sh "$LAB/$C/wrap.sh" "$O" ASTRAL_Q4_HOST_PARK=30720 ASTRAL_Q4_DROP_LOAD_CACHE=1 ASTRAL_SCHED=1 ASTRAL_Q4_PREFIX_POOL=12 ASTRAL_Q4_DEFAULT_SAMPLING=1 ASTRAL_Q4_THINKING_BUDGET=16384
{ python3 -IB scratch/hp/http_sum.py "$O"; python3 -IB scratch/sched/sched_http_sum.py "$O"; } > "$O/http_sum.txt" 2>&1
python3 -B $C/capture_gw.py check --dir "$O/capture" -n 100000 > "$O/check.txt" 2>&1; python3 -B $C/capture_gw.py stat --dir "$O/capture" >> "$O/check.txt" 2>&1
grep -c request_end "$O/requests.jsonl" >> "$O/check.txt"; cat "$O/capture/status.json" >> "$O/check.txt"; du -sh "$O/capture" >> "$O/check.txt"
echo "$(date +%T) DONE" >> "$O/WRAP.txt"
