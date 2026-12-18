#!/usr/bin/env bash
# Q4-24 (v3.0.460): a lab server on 127.0.0.1:18344 with the production environment (run.sh of qwen4-prod copied with sed: lab
# binary, port 18344, lab request log) and ASTRAL_Q4_PARK=<park MiB> plus EXTRA (e.g. ASTRAL_Q4_HOST_PARK=30720; production's own
# host tier switches, since v3.0.461 on its PARK line, its scheduler switch ASTRAL_SCHED=1, since v3.0.462, and its shared prefix
# pool ASTRAL_Q4_PREFIX_POOL=N, since v3.0.463, its default sampling ASTRAL_Q4_DEFAULT_SAMPLING=1, since v3.0.464, and its thinking
# budget ASTRAL_Q4_THINKING_BUDGET=N, since v3.0.465, are dropped so that EXTRA alone decides). Writes
# <out>/run_lab.sh, serve.txt and server.pid; returns once /ready answers.
# usage: bash scratch/hp/hp_serve.sh <binary> <out dir, absolute> <park MiB> [EXTRA ...]
set -u
B=${1:?binary}; O=${2:?out}; PARK=${3:?park MiB}; shift 3; EXTRA="$*"
[ -x "$B" ] || { echo "no binary $B"; exit 1; }
mkdir -p "$O"
sed -e "s#^exec \"\$P/bin/astral\"#echo \$\$ > $O/server.pid; exec $B#" \
    -e "s#--port 18343#--port 18344#" \
    -e "s#^export ASTRAL_REQUEST_LOG=.*#export ASTRAL_REQUEST_LOG=$O/requests.jsonl#" \
    -e "s#^export ASTRAL_Q4_PARK=3400 \(ASTRAL_Q4_HOST_PARK=[0-9]* \)\?\(ASTRAL_Q4_DROP_LOAD_CACHE=1 \)\?\(ASTRAL_SCHED=1 \)\?\(ASTRAL_Q4_PREFIX_POOL=[0-9]* \)\?\(ASTRAL_Q4_DEFAULT_SAMPLING=1 \)\?\(ASTRAL_Q4_THINKING_BUDGET=[0-9]* \)\?#export ASTRAL_Q4_PARK=$PARK $EXTRA #" \
    "$HOME/qwen4-prod/run.sh" > "$O/run_lab.sh"
for p in "--port 18344" "$O/server.pid; exec $B" "ASTRAL_REQUEST_LOG=$O/requests.jsonl" "^export ASTRAL_Q4_PARK=$PARK $EXTRA "; do
  grep -q -e "$p" "$O/run_lab.sh" || { echo "run_lab.sh lacks: $p"; exit 1; }
done
(setsid sh "$O/run_lab.sh" > "$O/serve.txt" 2>&1 < /dev/null &)
for i in $(seq 1 90); do
  sleep 5
  curl -sf -m 3 http://127.0.0.1:18344/ready > /dev/null 2>&1 && { echo "up after $((i*5)) s, pid $(cat "$O/server.pid")"; exit 0; }
done
echo "not up"; tail -5 "$O/serve.txt"; exit 1
