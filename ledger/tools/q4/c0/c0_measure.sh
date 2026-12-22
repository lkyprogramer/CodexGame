#!/usr/bin/env bash
# C0 (user go 2026-12-22): what merging rows of several sessions into one verify would cost, before any engine change. Fork
# 61133f6 (0a3184d + diagnostics), production run.sh environment, production stopped:
#   route  six token streams (c0_ids.py), 96 greedy steps each with every step's routed experts (ASTRAL_Q4_ROUTE_LOG=1): the
#          distinct experts that rows of 1 to 4 sessions need together
#   time   verify widths 1..16 at 12K tokens of context with the session's own tokens and with two mixed sets of four sessions'
#          tokens (more distinct experts at the same width), and at 150K with its own; the same runs again with the route log for
#          the distinct counts
# Measurement only, no pass criterion here: C0's decision rule is in the plan (batching goes on if the modelled total is >= 1.2x
# with two sessions and >= 1.4x with four).
# usage (from $LAB): (setsid bash scratch/c0/c0_measure.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
O="$LAB/scratch/c0"; R="$LAB/runs/q4/c0"; mkdir -p "$R"; [ -e "$R/STATUS" ] && { echo "STATUS exists" >&2; exit 1; }
cd "$LAB" || exit 1
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$R/STATUS"; }
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service; RL="$P/logs/requests.jsonl"; B="$LAB/runs/q4/bin/astral-q4-61133f6c"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
[ -x "$B" ] || { log "no binary"; exit 1; }
STOPPED=0; BAD=0
g() { guard > "$R/guard_$1.txt" 2>&1 || { BAD=1; log "guard rc=3 at $1"; exit 3; }; }
restore() {
  [ $STOPPED = 1 ] || return
  guard > "$R/guard_end.txt" 2>&1 || { log "guard failed: production left stopped"; return; }
  sudo -n /usr/bin/systemctl start $PROD; log "production start rc=$?"
  for _ in $(seq 72); do curl -sf -m 3 http://127.0.0.1:18343/ready > /dev/null 2>&1 && break; sleep 5; done
  log "production $(systemctl is-active $PROD) ready=$(curl -s -m 3 -o /dev/null -w '%{http_code}' http://127.0.0.1:18343/ready) free=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader)"
}
trap '[ $BAD = 1 ] && log "guard failed: production left stopped" || restore; log C0_DONE' EXIT
python3 -IB - "$P/run.sh" "$O" <<'PY' || { log "run.sh not as expected"; exit 1; }
import sys
s = open(sys.argv[1]).read(); a = 'export ASTRAL_REQUEST_LOG="$P/logs/requests.jsonl"'
assert s.count(a) == 1 and s.count('\nexec "$P/bin/astral" serve-qwen4 ') == 1
open(sys.argv[2] + "/cli_env.sh", "w").write(s[:s.index('\nexec "$P/bin/astral"') + 1].replace(a, 'unset ASTRAL_REQUEST_LOG') + 'export ASTRAL_PROF_VERIFY=greedy\n[ "${C0_ROUTE:-0}" = 1 ] && export ASTRAL_Q4_ROUTE_LOG=1 ASTRAL_PROF_ROUTE_IDS=1\nexec "$@"\n')
PY
python3 -IB "$O/c0_ids.py" "$LAB/runs/q4/p0d/N_replay_requests.jsonl" "$LAB/runs/q4/q417f_smoke/doc_65536.ids" "$O/ids" > "$R/ids.txt" 2>&1 || { log "ids failed"; exit 1; }
g before
idle=0; for _ in $(seq 40); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 15; done
[ "$idle" -ge 120 ] || { log "production busy (request log idle $idle s): stop"; exit 1; }
sudo -n /usr/bin/systemctl stop $PROD; log "production stop rc=$? (request log idle $idle s)"; STOPPED=1
for _ in $(seq 60); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB)"; exit 1; }
W=1,2,3,4,6,8,9,10,12,14,16
prof() {  # name, route 0/1, args...
  local n=$1 r=$2; shift 2
  C0_ROUTE=$r timeout 600 bash "$O/cli_env.sh" "$B" qwen4-prof "$M" "$R/$n" --tmax 4096 --draft "$D" "$@" > "$R/$n.log" 2>&1; log "$n rc=$? $(tail -1 "$R/$n.log" | cut -c1-160)"
}
prof time_own 0 --decode 64 --verify $W --reps 64 @"$O/ids/s12k.ids"
prof time_mix1 0 --decode 64 --verify $W --reps 64 --steps @"$O/ids/mix1.ids" @"$O/ids/s12k.ids"
prof time_mix2 0 --decode 64 --verify $W --reps 64 --steps @"$O/ids/mix2.ids" @"$O/ids/s12k.ids"
prof time_long 0 --decode 64 --verify $W --reps 64 @"$O/ids/s150k.ids"
g time
prof exp_own 1 --decode 64 --verify $W --reps 2 @"$O/ids/s12k.ids"
prof exp_mix1 1 --decode 1 --verify $W --reps 2 --steps @"$O/ids/mix1.ids" @"$O/ids/s12k.ids"
prof exp_mix2 1 --decode 1 --verify $W --reps 2 --steps @"$O/ids/mix2.ids" @"$O/ids/s12k.ids"
for s in s12k s60k s150k s5k s3k doc8k; do prof route_$s 1 --decode 96 --verify 1 --reps 1 @"$O/ids/$s.ids"; done
g after
