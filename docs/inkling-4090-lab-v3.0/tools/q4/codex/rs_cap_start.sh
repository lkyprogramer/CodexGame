#!/usr/bin/env bash
# v3.0.456 A1 diagnosis: lab server back on 127.0.0.1:18344 (run_lab.sh) and the logging proxy on <LAN address>:18344, so the
# Mac keeps its config while each request body is captured under runs/q4/rs/cap. usage: bash rs_cap_start.sh <lab server pid> <LAN address>
set -u
L=$HOME/inkling-lab-v3; O=$L/runs/q4/rs/serve; C=$L/runs/q4/rs/cap; H=$2
OLD=$1
mkdir -p "$C"; chmod 700 "$C"
tr '\0' ' ' < /proc/$OLD/cmdline | grep -q "astral-q4-0e7e0707 serve-qwen4" || { echo "pid $OLD is not the lab server"; exit 1; }
kill "$OLD"
for i in $(seq 1 60); do kill -0 "$OLD" 2>/dev/null || break; sleep 1; done
kill -0 "$OLD" 2>/dev/null && { echo "old still alive"; exit 1; }
echo "old $OLD stopped"
(setsid sh "$O/run_lab.sh" > "$O/serve.txt" 2>&1 < /dev/null &)
up=0
for i in $(seq 1 60); do
  sleep 5
  if curl -s -m 3 -o /dev/null -w "%{http_code}" http://127.0.0.1:18344/v1/codex/models | grep -q 200; then up=1; echo "server up after $((i*5)) s, pid $(cat $O/server.pid)"; break; fi
done
[ "$up" = 1 ] || { echo "server not up"; tail -5 "$O/serve.txt"; exit 1; }
(setsid python3 -IB $L/scratch/rs/rs_capture_proxy.py $H 18344 127.0.0.1 18344 "$C" > "$C/proxy.txt" 2>&1 < /dev/null &)
sleep 2
cat "$C/proxy.txt"; echo "proxy pid $(cat $C/proxy.pid)"
curl -s -m 3 -o /dev/null -w "catalog via proxy: %{http_code} " http://$H:18344/v1/codex/models; echo
curl -s -m 60 -H "Content-Type: application/json" --data-binary @"$O/lan_req.json" http://$H:18344/v1/responses > "$C/selftest_resp.json"
python3 -IB -c 'import json,sys; r=json.load(open(sys.argv[1])); print("responses via proxy:", r.get("status"), [c.get("text") for o in r.get("output",[]) if o.get("type")=="message" for c in o.get("content",[])])' "$C/selftest_resp.json"
ss -ltn | grep ":18344 "
ls -la "$C" | awk '{print $1, $5, $9}'
