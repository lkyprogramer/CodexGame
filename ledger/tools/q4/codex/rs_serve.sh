#!/usr/bin/env bash
# v3.0.456 R2: the Responses lab server on 127.0.0.1:18344 with the production environment (run.sh of qwen4-prod, copied with
# sed: lab binary, port 18344, lab request log) plus ASTRAL_RESPONSES=1 and ASTRAL_CODEX_CATALOG. Writes runs/q4/rs/serve/run_lab.sh,
# serve.txt and server.pid. usage: bash scratch/rs/rs_serve.sh <commit 8>
set -u
L=$HOME/inkling-lab-v3; O=$L/runs/q4/rs/serve; mkdir -p "$O"
C=${1:?commit 8}; B=$L/runs/q4/bin/astral-q4-$C
[ -x "$B" ] || { echo "no binary $B"; exit 1; }
cp "$L/scratch/rs/catalog.json" "$O/catalog.json"
sed -e "s#^exec \"\$P/bin/astral\"#echo \$\$ > $O/server.pid; exec $B#" \
    -e "s#--port 18343#--port 18344#" \
    -e "s#^export ASTRAL_REQUEST_LOG=.*#export ASTRAL_REQUEST_LOG=$O/requests.jsonl#" \
    -e "s#^export ASTRAL_Q4_LOOKUP=8\$#export ASTRAL_Q4_LOOKUP=8\nexport ASTRAL_RESPONSES=1 ASTRAL_CODEX_CATALOG=$O/catalog.json#" \
    "$HOME/qwen4-prod/run.sh" > "$O/run_lab.sh"
grep -c -E "18344|ASTRAL_RESPONSES=1|server.pid|runs/q4/rs/serve/requests.jsonl" "$O/run_lab.sh"
(setsid sh "$O/run_lab.sh" > "$O/serve.txt" 2>&1 < /dev/null &)
for i in $(seq 1 60); do
  sleep 5
  curl -s -m 3 -o /dev/null -w "%{http_code}" "http://127.0.0.1:18344/v1/codex/models" 2>/dev/null | grep -q 200 && { echo "up after $((i*5)) s, pid $(cat $O/server.pid)"; exit 0; }
done
echo "not up"; tail -5 "$O/serve.txt"; exit 1
