#!/usr/bin/env bash
# serve_preset.sh <binary> <out dir, absolute> ...: hp_serve.sh for a run script with a preset (RUNSH): a lab server on 127.0.0.1:18344 with
# RUNSH's settings as they are; further arguments (hp_serve.sh's switches) are part of the preset and ignored.
set -u
B=${1:?binary}; O=${2:?out}; R=${RUNSH:?run script}
mkdir -p "$O"
sed -e "s#^exec \"\$P/bin/astral\"#echo \$\$ > $O/server.pid; exec $B#" -e "s#--port 18343#--port 18344#" \
    -e "s#^export ASTRAL_REQUEST_LOG=.*#export ASTRAL_REQUEST_LOG=$O/requests.jsonl#" "$R" > "$O/run_lab.sh"
for p in "--port 18344" "$O/server.pid; exec $B" "ASTRAL_REQUEST_LOG=$O/requests.jsonl" "--preset"; do
  grep -q -e "$p" "$O/run_lab.sh" || { echo "run_lab.sh lacks: $p"; exit 1; }
done
(setsid sh "$O/run_lab.sh" > "$O/serve.txt" 2>&1 < /dev/null &)
for i in $(seq 1 90); do
  sleep 5
  curl -sf -m 3 http://127.0.0.1:18344/ready > /dev/null 2>&1 && { echo "up after $((i*5)) s, pid $(cat "$O/server.pid")"; exit 0; }
done
echo "not up"; tail -5 "$O/serve.txt"; exit 1
