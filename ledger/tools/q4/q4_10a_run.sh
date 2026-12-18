#!/usr/bin/env bash
# Q4-10a (contract: docs/07_tasks.md, Q4-10 row, v3.0.188): chunk and sparse-border invariance of the P0 session.
# The Q4-09b prompt (ids.txt of runs/q4/LATEST_Q409B: the first 6144 ids of the longest kept E1 long-window job, en)
# through qwen4-gpu --dump-layers 3,39 --tmax T (idle GPU, guard before and after each run):
#   T = 128   the base (Q4-09b's launch size; with the Q4-09b gpu files as a report-only replay across builds)
#   T = 1     one token per launch: single-query indexer, decode reader, raw-key ring of 4 rows
#   T = 171   launch edges split compressed blocks; edge 12 lands on 2,052, the first sparse token's block edge
#   T = 1000  large launches not aligned to blocks
#   T = 1026  two launches end at 2,052
# Then q4_10a_cmp.py (frozen gates). The layer files are deleted (sha256 stay in cmp.json; kept blocks stay) only when
# every run exited 0, the verdict is PASS and cmp.json has all 4 x 2 rows passing with G4 explicitly true (v3.0.193).
# usage: q4_10a_run.sh ASTRAL_BINARY
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd) || exit 1
XB=${1:?astral binary}; L=3,39; N=6144; ARMS="128 1 171 1000 1026"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; PY="$LAB/venv-convert/bin/python"
R9B=$(cat "$LAB/runs/q4/LATEST_Q409B" 2>/dev/null); [ -s "$R9B/ids.txt" ] || { echo "no Q4-09b run" >&2; exit 1; }
O="$LAB/runs/q4/q410a_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" && echo "$O" > "$LAB/runs/q4/LATEST_Q410A" || exit 1
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$O/STATUS"; }
cp "$R9B/ids.txt" "$O/ids.txt" || exit 1
runs_ok=1
log "prompt $(wc -w < "$O/ids.txt") ids from $R9B; binary $(sha256sum "$XB" | cut -c1-64)"
for T in $ARMS; do
  name=t$T
  guard > "$O/guard_$name.0.txt" 2>&1 || { log "guard rc=3 before $name"; exit 3; }
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "GPU busy before $name: $used MiB used"; runs_ok=0; continue; }
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 1000 > "$O/$name.mem" 2>/dev/null &
  S=$!
  timeout 3600 "$XB" qwen4-gpu "$M" "$O/$name" --capacity $N --dump-layers $L --tmax $T @"$O/ids.txt" > "$O/$name.log" 2>&1; c=$?
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$name rc=$c peak $(sort -n "$O/$name.mem" | tail -1) MiB: $(tail -1 "$O/$name.log")"
  [ $c = 0 ] || runs_ok=0
  guard > "$O/guard_$name.1.txt" 2>&1 || { log "guard rc=3 after $name"; exit 3; }
done
nice -n 19 "$PY" -I "$TOOLS/q4/q4_10a_cmp.py" "$O" $L 128 1,171,1000,1026 "$R9B" > "$O/cmp.out" 2>&1; log "cmp rc=$? $(tail -1 "$O/cmp.out")"
full=$("$PY" -I -c 'import json, sys; r = json.load(open(sys.argv[1])); k = ["t%s.L%s" % (t, l) for l in (3, 39) for t in (1, 171, 1000, 1026)]
print("yes" if r.get("verdict") == "PASS" and all(r["arms"].get(x, {}).get("pass") is True and r["arms"][x].get("g4") is True for x in k) else "no")' "$O/cmp.json" 2>/dev/null)
if [ "$(tail -1 "$O/cmp.out")" = "verdict PASS" ] && [ $runs_ok = 1 ] && [ "$full" = yes ]; then
  rm -f "$O"/t*.L*.f32; log "PASS: layer files deleted"
else
  log "layer files kept (runs_ok=$runs_ok, all 8 rows with G4: ${full:-no})"
fi
log DONE
