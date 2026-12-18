#!/usr/bin/env bash
# Q4-24 (v3.0.460): stops the lab server of <out dir> (its server.pid, checked to be serve-qwen4 on port 18344) and waits for it.
set -u
O=${1:?out}; P=$(cat "$O/server.pid" 2>/dev/null) || { echo "no pid"; exit 1; }
C=$(tr '\0' ' ' < /proc/$P/cmdline 2>/dev/null) || { echo "pid $P gone"; exit 0; }
case "$C" in *serve-qwen4*--port\ 18344*) ;; *) echo "pid $P is not the lab server: $C"; exit 1 ;; esac
kill -TERM "$P"
for i in $(seq 1 60); do sleep 1; [ -d /proc/$P ] || { echo "stopped after $i s"; exit 0; }; done
kill -KILL "$P"; sleep 3; echo "killed"
