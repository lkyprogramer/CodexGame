#!/usr/bin/env bash
# v3.0.456 A1: restart the Responses lab server on <LAN address>:18344 (was 127.0.0.1) so the Mac reaches it
# without an ssh tunnel. Same environment as run_lab.sh; only --host changes. usage: bash scratch/rs/rs_serve_lan.sh <old pid> <LAN address>
set -u
L=$HOME/inkling-lab-v3; O=$L/runs/q4/rs/serve; H=$2
OLD=$1
grep -q -- "--host 127.0.0.1 --port 18344" "$O/run_lab.sh" || { echo "run_lab.sh unexpected"; exit 1; }
sed -e "s#--host 127.0.0.1 --port 18344#--host $H --port 18344#" "$O/run_lab.sh" > "$O/run_lab_lan.sh"
echo "host lines: $(grep -c -- "--host $H --port 18344" "$O/run_lab_lan.sh")"
tr '\0' ' ' < /proc/$OLD/cmdline | grep -q "astral-q4-0e7e0707 serve-qwen4" || { echo "pid $OLD is not the lab server"; exit 1; }
kill "$OLD"
for i in $(seq 1 60); do kill -0 "$OLD" 2>/dev/null || break; sleep 1; done
kill -0 "$OLD" 2>/dev/null && { echo "old still alive"; exit 1; }
echo "old $OLD stopped"
(setsid sh "$O/run_lab_lan.sh" > "$O/serve_lan.txt" 2>&1 < /dev/null &)
for i in $(seq 1 60); do
  sleep 5
  if curl -s -m 3 -o /dev/null -w "%{http_code}" "http://$H:18344/v1/codex/models" 2>/dev/null | grep -q 200; then
    echo "up after $((i*5)) s, pid $(cat $O/server.pid)"; ss -ltn | grep ":18344 "
    printf '%s' '{"model":"openclaw/Qwen4-35B-A3B","stream":false,"max_output_tokens":512,"reasoning":{"effort":"low"},"input":[{"type":"message","role":"user","content":[{"type":"input_text","text":"Reply with exactly one word: pong"}]}]}' > "$O/lan_req.json"
    curl -s -m 60 -H "Content-Type: application/json" --data-binary @"$O/lan_req.json" "http://$H:18344/v1/responses" > "$O/lan_resp.json"
    python3 -IB -c 'import json,sys; r=json.load(open(sys.argv[1])); print("status", r.get("status"), "text", [c.get("text") for o in r.get("output",[]) if o.get("type")=="message" for c in o.get("content",[])], "usage", r.get("usage",{}).get("output_tokens"))' "$O/lan_resp.json"
    curl -s -m 3 -o /dev/null -w "127.0.0.1 now: %{http_code}\n" "http://127.0.0.1:18344/v1/codex/models"
    exit 0
  fi
done
echo "not up"; tail -5 "$O/serve_lan.txt"; exit 1
