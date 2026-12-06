#!/usr/bin/env bash
# Queue 2026-12-06j (v3.0.212): LQ-P00, the first profile ledger of the Qwen4 P0 session (contract: docs/07_tasks.md, LQ
# row, P00, v3.0.212). F = fork $2 (qwen4-prof). One GPU job at a time, guard before and after each; the clocks, the
# temperature and the power are read (nvidia-smi --query, read-only) before each run; CUDA_MODULE_LOADING=EAGER, so no
# phase pays for loading a kernel on its first launch. Per config (context s: Q4-11 a1,
# 51 ids; l: the first 16,000 ids of R01's l16; T 1 = the trunk, 2, 3 with --loop; d: the trunk with the DFlash2 draft
# attached, which adds a propose phase), all with verify widths 1,2,3,5,8 (k = 0, 1, 2, 4, 7 drafts):
#   A1, A2  qwen4-prof without a profiler (the production times; A2 checks they repeat)
#   B       the same under nsys profile --trace=cuda (no sampling); nsys stats exports the GPU and API traces as CSV and
#           lq_p00_ledger.py splits them into the phases (L_<c>.json)
# The verdict is lq_p00_check.py's alone (scratch/ copies); its receipt p00.json and ledger.md are on disk before the
# .nsys-rep, .sqlite and trace CSVs go (after a PASS only; the ledgers stay).
# usage (from $LAB): setsid bash scratch/queue_20261206j.sh <package commit> <F commit, full>
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261206j"; [ -e "$Q" ] && { echo "queue dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
G="$LAB/runs/queue_20261206g"; Q11="$LAB/runs/queue_20261206a"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; LQ="$LAB/dl_lq_7b08957d"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
PY="$LAB/venv-convert/bin/python"; CK="$LAB/scratch/lq_p00_check.py"; LG="$LAB/scratch/lq_p00_ledger.py"
for x in "$F" "$PY"; do [ -x "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }; done
[ -d "$D" ] || { log "missing $D"; log "RESULT not run"; exit 1; }
for x in "$CK" "$LG" "$G/l16.ids" "$Q11/a1.ids" "$LQ/ckpt_best.safetensors"; do [ -s "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }; done
command -v nsys > /dev/null || { log "no nsys"; log "RESULT not run"; exit 1; }
cp "$Q11/a1.ids" "$Q/s.ids" && "$PY" -I -c 'import sys; ids = open(sys.argv[1]).read().split(); open(sys.argv[2], "w").write(" ".join(ids[:16000]) + "\n")' "$G/l16.ids" "$Q/l.ids" \
  || { log "ids failed"; log "RESULT not run"; exit 1; }
log "package $PC; F $FC $(sha256sum "$F" | cut -c1-16); s $(wc -w < "$Q/s.ids") ids, l $(wc -w < "$Q/l.ids") ids; $(nsys --version)"
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
export CUDA_MODULE_LOADING=EAGER
cd "$LAB" || exit 1
g before
rcs=0
idle() { local used; used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] || { log "$1 rc=98: GPU busy ($used MiB used)"; rcs=1; return 1; }; }
gpu_state() { nvidia-smi --query-gpu=clocks.sm,clocks.mem,temperature.gpu,power.draw --format=csv,noheader | head -1; }
for c in s1 s2 s3 l1 l2 l3 s1d l1d; do
  ctx=${c:0:1}; t=${c:1:1}
  if [ "${c:2:1}" = d ]; then la=(--draft "$D"); elif [ "$t" = 1 ]; then la=(); else la=(--loop "$LQ" --passes "$t"); fi
  la+=(--verify 1,2,3,5,8)
  for r in A1 A2; do
    g "$r.$c.0"; idle "$r $c" || continue
    st=$(gpu_state)
    timeout 3600 "$F" qwen4-prof "$M" "$Q/${r}_$c" "${la[@]}" @"$Q/$ctx.ids" > "$Q/${r}_$c.log" 2>&1; x=$?
    log "$r $c rc=$x [$st]: $(tail -1 "$Q/${r}_$c.log")"; [ $x = 0 ] || rcs=1
    g "$r.$c.1"
  done
  g "B.$c.0"; idle "B $c" || continue
  st=$(gpu_state)
  timeout 3600 nsys profile --trace=cuda --sample=none --cpuctxsw=none --force-overwrite true -o "$Q/B_$c" "$F" qwen4-prof "$M" "$Q/B_$c" "${la[@]}" @"$Q/$ctx.ids" > "$Q/B_$c.log" 2>&1; x=$?
  log "B $c rc=$x [$st]: $(grep qwen4-prof: "$Q/B_$c.log" | tail -1)"; [ $x = 0 ] || rcs=1
  g "B.$c.1"
  nice -n 10 nsys stats --report cuda_gpu_trace,cuda_api_trace --format csv --output "$Q/B_$c" "$Q/B_$c.nsys-rep" > "$Q/stats_$c.log" 2>&1 \
    && nice -n 10 "$PY" -I "$LG" "$Q/B_$c.json" "$Q/B_${c}_cuda_gpu_trace.csv" "$Q/B_${c}_cuda_api_trace.csv" --out "$Q/L_$c.json" > "$Q/L_$c.out" 2>&1; x=$?
  log "ledger $c rc=$x: $(tail -1 "$Q/L_$c.out" 2>/dev/null)"; [ $x = 0 ] || rcs=1
done
# The verdict is the check's alone; the traces go only after it says PASS and its receipt is on disk.
"$PY" -I "$CK" "$Q" --rcs "$rcs" --out "$Q/p00.json" > "$Q/p00.out" 2>&1; cc=$?
V=$(tail -1 "$Q/p00.out"); { [ "$cc" = 0 ] && [ "$V" = PASS ]; } || V=FAIL
sync
log "P00 check rc=$cc: $V"
if [ "$V" = PASS ] && [ -s "$Q/p00.json" ] && [ -s "$Q/ledger.md" ]; then
  rm -f "$Q"/B_*.nsys-rep "$Q"/B_*.sqlite "$Q"/B_*_cuda_gpu_trace.csv "$Q"/B_*_cuda_api_trace.csv
  log "traces deleted (ledgers kept)"
else
  log "all files kept (check $V)"
fi
g after
log "RESULT LQ-P00 profile ledger verdict $V"
log "QUEUE_DONE"
