#!/usr/bin/env bash
# Queue 2026-12-05a: Q4-09, then Q4-09b (contracts: docs/07_tasks.md, Q4 M1 row, v3.0.183). Waits for queue x and runs
# only when queue x wrote "RESULT PASS". Tools come from the lab package at the commit given as $1, unpacked to
# $LAB/pkg_<commit> (env.sh exports its own PKG, so the commit is an argument, not a variable);
# binaries: astral-q4-67b537b4 (fork q4-m0) and, for Q4-09b's G7, astral-q4-f39b7c24 (the build before the raw-key ring).
# QUEUE_DONE only says the queue ended; the outcome is the RESULT line (the two verdicts).
# usage (from $LAB): setsid bash scratch/queue_20261205a.sh <package commit>
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261205a"; [ -e "$Q" ] && { echo "queue dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}
P="$LAB/pkg_$PC"; B="$LAB/runs/q4/bin/astral-q4-67b537b4"; OLD="$LAB/runs/q4/bin/astral-q4-f39b7c24"
C=67b537b434218a911c1e8c160b98e8a72f6912ea; X="$LAB/runs/queue_20261204x/STATUS"
log "waiting for queue x (package $PC)"
while ! grep -q QUEUE_DONE "$X" 2>/dev/null; do
  pgrep -f '^bash scratch/queue_20261204x[.]sh$' > /dev/null || { sleep 5; grep -q QUEUE_DONE "$X" 2>/dev/null && break; log "queue x ended without QUEUE_DONE"; log "RESULT not run"; exit 1; }
  sleep 60
done
grep -q "RESULT PASS" "$X" || { log "queue x: $(grep RESULT "$X" | tail -1); Q4-09 not run"; log "RESULT not run"; log QUEUE_DONE; exit 0; }
[ -x "$B" ] && [ -x "$OLD" ] && [ -f "$P/tools/q4/q4_09_run.sh" ] || { log "binary or package missing"; log "RESULT not run"; exit 1; }
log "Q4-09 start: binary $(sha256sum "$B" | cut -c1-16)"
bash "$P/tools/q4/q4_09_run.sh" "$B" "$C" > "$Q/q409.log" 2>&1; c=$?
R9=$(cat "$LAB/runs/q4/LATEST_Q409"); log "Q4-09 rc=$c $(tail -1 "$R9/STATUS")"
[ $c = 3 ] && { log "guard rc=3: stopped"; exit 3; }
R9B=/nonexistent
if [ -s "$R9/e1.kept.jobs.jsonl" ]; then
  bash "$P/tools/q4/q4_09b_run.sh" "$B" "$OLD" > "$Q/q409b.log" 2>&1; c=$?
  R9B=$(cat "$LAB/runs/q4/LATEST_Q409B"); log "Q4-09b rc=$c $(tail -1 "$R9B/STATUS")"
  [ $c = 3 ] && { log "guard rc=3: stopped"; exit 3; }
else
  log "no kept E1 jobs: Q4-09b not run"
fi
log "RESULT Q4-09 $(tail -1 "$R9/cmp.out" 2>/dev/null || echo none); Q4-09b $(tail -1 "$R9B/cmp.out" 2>/dev/null || echo none)"
log QUEUE_DONE
