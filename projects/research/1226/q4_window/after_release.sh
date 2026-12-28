#!/usr/bin/env bash
# Invoke only after the named peer has explicitly confirmed restoration and release.
set -eo pipefail
umask 077
peer=01a2afd9-f258-7d93-a739-eaec0bb10973
pin=2de61745521b3502e44788e3d59090650d4bb52609e3c2b3c6e2a00cd8b1ffe9
if [[ $# != 1 || $1 != "$peer" ]]; then
    echo "Missing confirmed handoff from the nominated peer" >&2
    exit 2
fi
source "$HOME/inkling-lab-v3/env.sh"
cd "$HOME/inkling-lab-v3/runs/q4/q4_fourth_20261228"
if [[ -e run || -e ../.gpu-maintenance ]]; then
    echo "Window already used or still reserved" >&2
    exit 1
fi
printf '%s  plan.json\n' "$pin" | sha256sum --check -
session=$(mktemp -d "$PWD/launch.XXXXXXXX")
nohup setsid bash -c 'echo "$$" > "$1/pid"; exec python3 -IB lab_window.py enter --pin "$2" --handoff "$3"' \
    q4-window "$session" "$pin" "$peer" </dev/null >"$session/status.log" 2>&1 &
echo "Supervisor submitted. Inspect ${session##*/}/status.log and run/window.json."
