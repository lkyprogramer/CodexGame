#!/usr/bin/env bash
# v3.0.482: Glimmer lab server for the client gates: llama-server on 18346 and the capture gateway on 18344 in front of it.
# usage: gl_serve.sh <ignored> <out dir> [...]   writes server.pid, serve.txt; draft flags from scratch/gl/best.txt
O=$2; mkdir -p "$O"; source "$HOME/inkling-lab-v3/scratch/gl/gl_lib.sh"; ulimit -s 1048576
gl_up main -c 204800 -b 4096 -ub 512 $DRAFT $(cat scratch/gl/best.txt) || exit 1
ln -sf serve_main.txt "$O/serve.txt"; : >> "$O/requests.jsonl"
(setsid python3 -I -B "$HOME/qwen4-prod/gateway/capture_gw.py" serve --listen 18344 --upstream $PORT --dir "$O/capture" --engine-pid $GP > "$O/gateway.txt" 2>&1 < /dev/null &)
for _ in $(seq 40); do curl -sf -m 2 http://127.0.0.1:18344/health > /dev/null 2>&1 && exit 0; sleep 0.25; done; exit 1
