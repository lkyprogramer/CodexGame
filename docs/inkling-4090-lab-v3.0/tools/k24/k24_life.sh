#!/usr/bin/env bash
# K24 lifecycle check (v3.0.74; gates written before any run). Prototype $LAB/scratch/k24 (ASTRAL_PREFILL_REUSE, default off).
# One serve process per arm (off, then on): DSpark (--draft, k 6) plus DFlash2 (--draft-alt, --alt-from 16384), --ctx 32768,
# ASTRAL_PREFILL_LOG=1, ASTRAL_SPEC_LOG with ASTRAL_SPEC_LOG_PROPOSALS=1. k24_life.py sends one fixed sequence: draft swaps in both
# directions, replay across requests with the same draft, a disconnect (RST) after two target blocks, a 10,000-token prompt with a
# tail block right after it, a plain request with the drafts loaded, a 1,000-token prompt, and A's prompt again at the end.
# Gates:
#  tokens   every completed request returns 64 tokens and the same text, finish_reason and usage off vs on; I equals A in each arm.
#  rounds   ASTRAL_SPEC_LOG rows without "ms" (pos, k, acc, anchor, proposed, emitted, next_pos) equal off vs on, same count, > 0
#           (spec output equals plain whatever the draft does, so the draft's proposals are what shows a stale draft buffer).
#  cancel   E in each arm: exactly one cancel event, the last of E's prefill events, 0 <= pos < 30000.
#  marker   "K24 prefill graph reused" in the on log, absent from the off log.
#  verdict  PASS only if all hold (exit 0); otherwise FAIL (exit 1). guard before and after (exit 3 = stop and notify).
# usage: k24_life.sh   (k24_life.py and k24_life_judge.py next to it)
set -u
source "$HOME/inkling-lab-v3/env.sh"
H=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
AST="$LAB/scratch/k24/target/release/astral"; A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; PY="$LAB/venv/bin/python"
CK="$MODELS/inkling-native"; DS="$MODELS/inkling-native"; DF="$MODELS/dflash2"; PORT=8797
O="$LAB/runs/k24/life_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O"; echo "$O" > "$LAB/runs/k24/LATEST_LIFE"
guard > "$O/guard_before.txt" 2>&1 || exit 3
{ sha256sum "$AST" "$A1" "$H/k24_life.py" "$H/k24_life_judge.py" "$H/k24_life.sh"; git -C "$LAB/scratch/k24" log --oneline -1; date -u +%FT%TZ; } > "$O/identity.txt"
for arm in off on; do
  r=(X=1); [ $arm = on ] && r=(ASTRAL_PREFILL_REUSE=1)
  : > "$O/spec_$arm.jsonl"
  env "${r[@]}" ASTRAL_PREFILL_LOG=1 ASTRAL_SPEC_LOG="$O/spec_$arm.jsonl" ASTRAL_SPEC_LOG_PROPOSALS=1 "$AST" serve "$A1" --checkpoint "$CK" \
    --draft "$DS" --draft-alt "$DF" --alt-from 16384 --k 6 --host 127.0.0.1 --port $PORT --ctx 32768 > "$O/serve_$arm.log" 2>&1 & SP=$!
  up=0
  for _ in $(seq 600); do
    curl -sf "http://127.0.0.1:$PORT/health" > /dev/null 2>&1 && { up=1; break; }
    kill -0 $SP 2> /dev/null || break
    sleep 1
  done
  if [ $up = 1 ]; then
    "$PY" -I "$H/k24_life.py" $PORT "$LAB/runs/t17/inputs/ids.json" --log "$O/serve_$arm.log" --out "$O/life_$arm.json" > "$O/life_$arm.txt" 2>&1
    echo "$arm driver rc=$?"
  else
    echo "$arm not up"; tail -5 "$O/serve_$arm.log"
  fi
  kill $SP 2> /dev/null; wait $SP 2> /dev/null; sleep 3
done 2>&1 | tee "$O/run.txt"
guard > "$O/guard_after.txt" 2>&1 || { echo "guard_after rc=3"; exit 3; }
"$PY" -I "$H/k24_life_judge.py" "$O" | tee "$O/verdict.txt"
v=${PIPESTATUS[0]}
echo "K24_LIFE_DONE rc=$v"; exit $v
