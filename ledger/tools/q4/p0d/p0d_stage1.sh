#!/usr/bin/env bash
# v3.0.493 P0 deployment gate, stage 1 (user go 2026-12-22: stop production, full gate, deploy when it passes). N = fork 0cbfa6a
# (the P0 fixes of v3.0.492), P = the production binary (b0399f7), both with the production run.sh environment. Production stopped:
#   1. the full selftest of N
#   2. N qwen4-turns --score with the production switches (split LM head, ASTRAL_P1_PREFILL=all, more than 8 logits rows a launch)
#   3. lab servers N, then P (port 18355, own request log with round_log): the 102-request Pi set, seed 487000 + i, then
#      p0d_http_check.py (prefix reuse after a stop string, refused requests)
# Criteria, fixed before the run: selftest rc 0 and no failed case; --score rc 0, every replay bitwise, |mean NLL delta| of reuse,
# split and p0_prefix <= 0.01 and argmax agreement >= 0.97; both arms 102/102 the same deltas as v3.0.490's S1 (the deployed
# configuration); N/P round time <= 1.01 and prefill <= 1.03; every p0d_http_check line of N PASS (P's lines only show the old
# behaviour). Production is started again at the end; it stays stopped if the driver guard fails.
# usage (from $LAB): (setsid bash scratch/p0d/p0d_stage1.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
O="$LAB/scratch/p0d"; R="$LAB/runs/q4/p0d"; mkdir -p "$R"; [ -e "$R/STATUS" ] && { echo "STATUS exists" >&2; exit 1; }
cd "$LAB" || exit 1
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$R/STATUS"; }
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service; RL="$P/logs/requests.jsonl"
BN="$LAB/runs/q4/bin/astral-q4-0cbfa6a4"; BP="$P/bin/astral"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
SET="$LAB/runs/q4/v2s0/replay_set.jsonl"; RP="$LAB/scratch/v2/q4_v2_487_replay.py"
[ "$(sha256sum "$BN" | cut -d' ' -f1)" = ac2008c6189502f48830f8af7c4239031685dc81fce7368e4aefa2d7af539146 ] || { log "N sha mismatch"; exit 1; }
[ "$(sha256sum "$BP" | cut -d' ' -f1)" = be3237625d5e626f2b9c055591ab222200d478c283151e65390b33276c3ffed4 ] || { log "P is not b0399f7"; exit 1; }
STOPPED=0; BAD=0
g() { guard > "$R/guard_$1.txt" 2>&1 || { BAD=1; log "guard rc=3 at $1"; exit 3; }; }
restore() {
  [ $STOPPED = 1 ] || return
  guard > "$R/guard_end.txt" 2>&1 || { log "guard failed: production left stopped"; return; }
  sudo -n /usr/bin/systemctl start $PROD; log "production start rc=$?"
  for _ in $(seq 72); do curl -sf -m 3 http://127.0.0.1:18343/ready > /dev/null 2>&1 && break; sleep 5; done
  log "production $(systemctl is-active $PROD) ready=$(curl -s -m 3 -o /dev/null -w '%{http_code}' http://127.0.0.1:18343/ready) free=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader)"
}
trap '[ $BAD = 1 ] && log "guard failed: production left stopped" || restore; log P0D_DONE' EXIT
python3 -IB - "$P/run.sh" "$O" <<'PY' || { log "run.sh not as expected"; exit 1; }
import sys
s = open(sys.argv[1]).read()
a = 'export ASTRAL_REQUEST_LOG="$P/logs/requests.jsonl"'
assert s.count(a) == 1 and s.count('\nexec "$P/bin/astral" serve-qwen4 ') == 1 and s.count('--port 18343') == 1 and s.count('export ASTRAL_Q4_SAMPLE_SEL=1\n') == 1
lab = s.replace(a, 'export ASTRAL_REQUEST_LOG="$P0LOG" ASTRAL_REQUEST_LOG_ROUNDS=1')
open(sys.argv[2] + "/lab_run.sh", "w").write(lab.replace('\nexec "$P/bin/astral" serve-qwen4 ', '\nexec "$P0BIN" serve-qwen4 ').replace('--port 18343', '--port 18355'))
i = s.index('\nexec "$P/bin/astral"')
open(sys.argv[2] + "/cli_env.sh", "w").write(s[:i + 1].replace(a, 'unset ASTRAL_REQUEST_LOG') + 'export ASTRAL_Q4_TMAX=1024\nexec "$@"\n')
PY
g before
idle=0; for _ in $(seq 40); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 15; done
[ "$idle" -ge 120 ] || { log "production busy (request log idle $idle s): stop"; exit 1; }
sudo -n /usr/bin/systemctl stop $PROD; log "production stop rc=$? (request log idle $idle s)"; STOPPED=1
for _ in $(seq 60); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB)"; exit 1; }
timeout 1800 nice -n 5 "$BN" selftest > "$R/selftest.txt" 2>&1; log "selftest rc=$? $(tail -1 "$R/selftest.txt")"
g selftest
timeout 1800 bash "$O/cli_env.sh" "$BN" qwen4-turns "$M" "$D" "$R/score" --turns 32768,36864,40960 --chain --score --n 256 --tmax 1024 @"$LAB/runs/q4/q417f_smoke/doc_65536.ids" > "$R/score.log" 2>&1; log "score rc=$?"
g score
stopall() { local p=$1 c; for c in $(cat /proc/$p/task/*/children 2>/dev/null); do stopall "$c"; done; kill -TERM "$p" 2>/dev/null; }
arm() {  # name, binary
  local n=$1 bp ok=0 t
  (P0LOG="$R/$n"_requests.jsonl P0BIN="$2" setsid bash "$O/lab_run.sh" > "$R/$n"_server.log 2>&1 < /dev/null & echo $! > "$O/$n.pid")
  sleep 2; bp=$(cat "$O/$n.pid")
  for _ in $(seq 120); do curl -sf -m 3 http://127.0.0.1:18355/ready > /dev/null 2>&1 && { ok=1; break; }; sleep 5; done
  if [ $ok = 1 ]; then
    log "$n up"; t=$(date +%s)
    python3 -IB "$RP" run "$SET" http://127.0.0.1:18355 "$R/$n"_replay.jsonl --seed 487000; log "$n replay rc=$? $(( $(date +%s) - t )) s"
    cp "$R/$n"_requests.jsonl "$R/$n"_replay_requests.jsonl
    timeout 900 python3 -IB "$O/p0d_http_check.py" 127.0.0.1 18355 > "$R/$n"_check.txt 2>&1; log "$n check rc=$? $(grep -c PASS "$R/$n"_check.txt) PASS $(grep -c FAIL "$R/$n"_check.txt) FAIL"
  else log "$n not up"; fi
  stopall "$bp"; for _ in $(seq 60); do kill -0 "$bp" 2>/dev/null || break; sleep 1; done; log "$n stopped; panic lines $(grep -c -i panic "$R/$n"_server.log)"; g "$n"; sleep 5
}
arm N "$BN"; arm P "$BP"
restore; STOPPED=0
for n in N P; do python3 -IB "$RP" same "$LAB/runs/q4/s4a/S1_replay.jsonl" "$R/$n"_replay.jsonl > "$R/same_$n.txt" 2>&1; log "S1 vs $n $(cat "$R/same_$n.txt")"; done
python3 -IB "$O/p0d_verdict.py" "$R" > "$R/verdict.txt" 2>&1; log "verdict rc=$? $(tail -1 "$R/verdict.txt")"
