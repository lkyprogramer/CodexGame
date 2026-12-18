#!/usr/bin/env bash
# v3.0.456: restore production with the Responses route (user approved 2026-12-17): stop the capture proxy and the lab server by
# PID, drop the capture directory, start openclaw-qwen38-next and wait for it. usage: bash rs_restore.sh <proxy pid> <lab pid>
set -u
L=$HOME/inkling-lab-v3; PX=$1; LAB=$2
tr '\0' ' ' < /proc/$PX/cmdline | grep -q "rs_capture_proxy.py" || { echo "pid $PX is not the capture proxy"; exit 1; }
tr '\0' ' ' < /proc/$LAB/cmdline | grep -q "astral-q4-0e7e0707 serve-qwen4" || { echo "pid $LAB is not the lab server"; exit 1; }
kill "$PX" "$LAB"
for i in $(seq 1 60); do kill -0 "$PX" 2>/dev/null || kill -0 "$LAB" 2>/dev/null || break; sleep 1; done
kill -0 "$PX" 2>/dev/null && { echo "proxy still alive"; exit 1; }
kill -0 "$LAB" 2>/dev/null && { echo "lab server still alive"; exit 1; }
echo "proxy $PX and lab server $LAB stopped"
rm -rf "$L/runs/q4/rs/cap"
ss -ltn | grep -E ":1834[34] " || echo "18343/18344 free"
sudo -n /usr/bin/systemctl start openclaw-qwen38-next.service || { echo "start failed"; exit 1; }
for i in $(seq 1 72); do
  sleep 5
  if curl -s -m 3 -o /dev/null -w "%{http_code}" http://127.0.0.1:18343/v1/codex/models | grep -q 200; then echo "prod up after $((i*5)) s"; break; fi
done
systemctl is-active openclaw-qwen38-next.service
ss -ltn | grep -E ":(18343|28343) "
