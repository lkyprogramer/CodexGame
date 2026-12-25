#!/usr/bin/env bash
# chain3.sh <name> <old sha8> <mid sha8> <new sha8>: stops production once idle for 120 s, selftest, replay arms old/mid/new/old/new, limits, HTTP gate; production is started again whatever happens.
cd "$HOME/inkling-lab-v3" || exit 1
source env.sh > /dev/null 2>&1
P=openclaw-qwen38-next.service; O=runs/q4/gov/$1.chain; B=runs/q4/bin/astral-q4-
[ -e "$O" ] && exit 1
say() { echo "$(date -u +%FT%TZ) $*" >> "$O"; }
idle() { echo $(( $(date +%s) - $(stat -c %Y "$HOME/qwen4-prod/logs/requests.jsonl") )); }
for _ in $(seq 120); do [ "$(idle)" -ge 120 ] && break; sleep 15; done
[ "$(idle)" -ge 120 ] || { say "production busy, nothing done"; say CHAIN_DONE; exit 1; }
back() { sudo -n /usr/bin/systemctl start $P; for _ in $(seq 90); do curl -sf -m 3 http://127.0.0.1:18345/ready > /dev/null && break; sleep 2; done; say "production $(systemctl is-active $P) ready $(curl -s -m 3 http://127.0.0.1:18345/ready)"; say CHAIN_DONE; }
trap back EXIT
say "idle $(idle) s, stopping"; sudo -n /usr/bin/systemctl stop $P; sleep 5
mkdir -p runs/q4/gov/$1st; ASTRAL_CUDA_ARCHS=89 "$B$4" selftest > runs/q4/gov/$1st/selftest.txt 2>&1; echo "rc=$?" >> runs/q4/gov/$1st/selftest.txt
RUNSH=scratch/gov/run.preset.sh bash scratch/gov/gate.sh "$1" "a1|$B$2||pi" "m1|$B$3||pi" "b1|$B$4||pi" "a2|$B$2||pi" "b2|$B$4||pi,par4,check,ref,lim" > /dev/null 2>&1
say "gate done"
bash scratch/gov/http.sh "$1h" "$B$4" "$HOME/qwen4-prod/draft/dflash2-ft-d2f2892f" > /dev/null 2>&1
say "http done"
