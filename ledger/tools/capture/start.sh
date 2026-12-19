#!/bin/sh
# Starts the capture gateway on 127.0.0.1:18343 and the engine of a run.sh behind it on 18345 (v3.0.481).
# The run.sh itself stays as it is (the lab scripts copy it); only its port is changed, in a copy made here at every start.
# usage: exec start.sh <run.sh> [<capture dir>]     rollback: exec the run.sh directly
RUN=${1:?run.sh}; DIR=${2:-$HOME/capture}; HERE=$(dirname "$(readlink -f "$0")")
umask 022; mkdir -p "$DIR"; chmod 700 "$DIR"
COPY=$HERE/run.behind-gateway.sh
sed 's#--port 18343#--port 18345#' "$RUN" > "$COPY.tmp" && mv "$COPY.tmp" "$COPY"
grep -q -e '--port 18345' "$COPY" || { echo "start.sh: no --port 18343 in $RUN, starting without the gateway" >&2; exec sh "$RUN"; }
# $$ is the engine once exec has run: the loop and the gateway end with it.
( while [ -d /proc/$$ ]; do
    python3 -I -B "$HERE/capture_gw.py" serve --listen 18343 --upstream 18345 --dir "$DIR" --identity "$(dirname "$RUN")/IDENTITY.json" --engine-pid $$
    sleep 1
  done ) &
exec sh "$COPY"
