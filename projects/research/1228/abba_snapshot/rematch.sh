#!/usr/bin/env bash
# n24: lab servers on port 18355 with the environment of production's run.sh, or of RUNSH=<file>. Never starts or stops production; stops at once if it is running.
# usage (from $LAB): (setsid bash scratch/n24/gate.sh <out name> "<arm>|<binary>|<NAME=VALUE ... -NAME ...>|<set,set ...>" ... > /dev/null 2>&1 < /dev/null &)
# sets: ref parN check eval pi pisN moves dset:<file>:<seconds>[:<from>] cold:<file>. -NAME unsets a switch of run.sh; DDIR=<dir> takes another draft.
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
NAME=${1:?}; shift
O="$LAB/scratch/n24"; T2="$LAB/scratch/kv2"; R="$LAB/runs/q4/gov/$NAME"; mkdir -p "$R"; [ -e "$R/STATUS" ] && { echo "STATUS exists" >&2; exit 1; }
cd "$LAB" || exit 1
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$R/STATUS"; }
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service
SET="$LAB/runs/q4/v2s0/replay_set.jsonl"; RP="$LAB/scratch/v2/q4_v2_487_replay.py"; TU="$T2/turns.py"
trap 'log GATE_DONE' EXIT
[ "$(systemctl is-active $PROD)" = inactive ] || { log "production is not stopped"; exit 1; }
used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] || { log "GPU busy ($used MiB)"; exit 1; }
g() { guard > "$R/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1: STOP"; exit 3; }; }
python3 -IB - "${RUNSH:-$P/run.sh}" "$R/lab_run.sh" <<'PY' || { log "run.sh not as expected"; exit 1; }
import re, sys
s = open(sys.argv[1]).read()
a, e = 'export ASTRAL_REQUEST_LOG="$P/logs/requests.jsonl"', '\nexec "$P/bin/astral" serve-qwen4 '
assert s.count(a) == 1 and s.count(e) == 1 and re.findall(r'--port (\d+)', s) == ["18343"] and s.count('--draft "$D"') == 1
s = s.replace(a, 'export ASTRAL_REQUEST_LOG="$P0LOG" ASTRAL_REQUEST_LOG_ROUNDS=1')
s = s.replace(e, '\nfor kv in $KENV; do case $kv in -*) unset "${kv#-}";; *) export "$kv";; esac; done\nexec "$P0BIN" serve-qwen4 ')
open(sys.argv[2], "w").write(s.replace('--port 18343', '--port 18355').replace('--draft "$D"', '--draft "${DDIR:-$D}"'))
PY
g before
stopall() { local p=$1 c; for c in $(cat /proc/$p/task/*/children 2>/dev/null); do stopall "$c"; done; kill -TERM "$p" 2>/dev/null; }
arm() {
  local n bin env sets bp ok=0 t x f mon b0 rc
  IFS='|' read -r n bin env sets <<< "$1"
  bin=$(realpath -e "$bin") || { log "$n: no binary"; exit 1; }
  log "$n $(sha256sum "$bin" | cut -c1-16) env: $env"
  (P0LOG="$R/$n"_requests.jsonl P0BIN="$bin" KENV="$env" setsid bash "$R/lab_run.sh" > "$R/$n"_server.log 2>&1 < /dev/null & echo $! > "$R/$n.pid")
  sleep 2; bp=$(cat "$R/$n.pid")
  for _ in $(seq 120); do curl -sf -m 3 http://127.0.0.1:18355/ready > /dev/null 2>&1 && { ok=1; break; }; kill -0 "$bp" 2>/dev/null || break; sleep 2; done
  if [ $ok = 1 ]; then
    log "$n up free=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader)"
    nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits -lms 500 > "$R/$n"_free.txt 2>/dev/null & mon=$!
    for x in ${sets//,/ }; do
      t=$(date +%s); b0=$(stat -c %s "$R/$n"_requests.jsonl 2>/dev/null || echo 0); f=${x%%:*}
      case $x in
        seen) timeout 9600 python3 -IB "$Q/publish/rematch.py" "$R" serve "$n" > "$R/$n"_seen.txt 2>&1;;
        ref) timeout 1500 python3 -IB "$TU" run "$T2/turns.jsonl" 127.0.0.1 18355 "$R/$n"_ref.jsonl 1 > "$R/$n"_ref.txt 2>&1;;
        par?) timeout 1500 python3 -IB "$TU" run "$T2/turns.jsonl" 127.0.0.1 18355 "$R/$n"_$x.jsonl "${x:3:1}" > "$R/$n"_$x.txt 2>&1;;
        pi) python3 -IB "$RP" run "$SET" http://127.0.0.1:18355 "$R/$n"_pi.jsonl --seed 487000 > "$R/$n"_pi.txt 2>&1;;
        pis?) python3 -IB "$RP" run "$SET" http://127.0.0.1:18355 "$R/$n"_$x.jsonl --seed $((487000 + 1000 * ${x:3:1})) > "$R/$n"_$x.txt 2>&1;;
        dset:*) IFS=: read -r _ a b c <<< "$x"; python3 -IB "$LAB/scratch/draftft/run.py" "$a" 127.0.0.1 18355 "$R/$n"_dset.jsonl "$b" --from "${c:-0}" > "$R/$n"_dset.txt 2>&1;;
        cold:*) timeout 1800 python3 -IB "$O/cold.py" "${x#cold:}" 127.0.0.1 18355 "$R/$n"_cold.jsonl > "$R/$n"_cold.txt 2>&1;;
        eval) timeout 1800 bash "$LAB/scratch/kv3/kv3_eval.sh" "$LAB/scratch/kv3/items.jsonl" http://127.0.0.1:18355 "$R/$n"_eval > "$R/$n"_eval.txt 2>&1;;
        ev[1-9]) timeout 1800 bash "$O/eval2.sh" "$LAB/scratch/kv3/items.jsonl" http://127.0.0.1:18355 "$R/$n"_$x nothink "${x:2}" > "$R/$n"_$x.txt 2>&1;;
        evg) timeout 1800 bash "$O/eval2.sh" "$LAB/scratch/kv3/items.jsonl" http://127.0.0.1:18355 "$R/$n"_$x greedy 0 > "$R/$n"_$x.txt 2>&1;;
        check) timeout 900 python3 -IB "$LAB/scratch/p0d/p0d_http_check.py" 127.0.0.1 18355 > "$R/$n"_check.txt 2>&1;;
        lim) timeout 600 python3 -IB "$LAB/scratch/gov/limits_check.py" 127.0.0.1 18355 > "$R/$n"_lim.txt 2>&1;;
        *) log "no set $x";;
      esac
      rc=$?; log "$n $f rc=$rc $(( $(date +%s) - t )) s $(tail -1 "$R/$n"_$f.txt 2>/dev/null | cut -c1-200)"
      tail -c +$((b0 + 1)) "$R/$n"_requests.jsonl > "$R/$n"_"$f"_requests.jsonl
      kill -0 "$bp" 2>/dev/null || { log "$n: the server is gone"; break; }
    done
    kill "$mon" 2>/dev/null; log "$n least free $(sort -n "$R/$n"_free.txt | head -1) MiB"
  else log "$n not up: $(tail -2 "$R/$n"_server.log | tr '\n' ' ' | cut -c1-300)"; fi
  stopall "$bp"; for _ in $(seq 60); do kill -0 "$bp" 2>/dev/null || break; sleep 1; done
  log "$n stopped; panic lines $(grep -c -i panic "$R/$n"_server.log); error lines $(grep -c -E 'failed|no room|astral: reset' "$R/$n"_server.log)"; g "$n"; sleep 4
}
for a in "$@"; do arm "$a"; done
