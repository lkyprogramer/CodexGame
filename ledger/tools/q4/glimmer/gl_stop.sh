#!/usr/bin/env bash
# v3.0.482: stops the server of gl_serve.sh by its pid, after checking what it is; the gateway ends with it
P=$(cat "$1/server.pid") || exit 1; tr '\0' ' ' < /proc/$P/cmdline 2>/dev/null | grep -q 'llama-server.*--port 18346' || { echo "pid $P is not the lab server"; exit 0; }
kill "$P"; for i in $(seq 60); do [ -d /proc/$P ] || { echo "stopped"; exit 0; }; sleep 0.5; done; kill -KILL "$P"
