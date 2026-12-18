#!/usr/bin/env bash
# T44 capacity to 200K (user target, 2026-11-28): above MAX_CONTEXT (132096) a session is always KV8,
# up to MAX_CONTEXT_KV8 = 205824. Real T17-corpus prompts.
#  1. plain generate, 64 tokens after L = 163840 / 204800 tokens: prefill s, decode tok/s, peak MiB;
#  2. spec-generate at L = 204800, 256 tokens: DFlash2 k = 7 and DSpark k = 6 (each also decodes
#     plainly), peak MiB;
#  3. pass-key retrieval through serve --ctx 205824 --no-draft at 128K / 160K / 200K, depths
#     0.1 / 0.5 / 0.9, max_tokens 1024; found (key in answer or reasoning) and answer_found.
# usage: t44_cap.sh [parts: plain spec needle (default all); needle cases "C:depth ..." in NEEDLE,
#        max_tokens in NEEDLE_MAX (default 1024), wording in NEEDLE_WORDING (secret | neutral, default
#        secret); full replies saved as needle_<C>_<depth>[_<wording>].json]
set -u
PARTS=${1:-plain spec needle}
source "$HOME/inkling-lab-v3/env.sh"
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; CK="$MODELS/inkling-native"
AST="$LAB/src/astral/target/release/astral"; PY="$LAB/venv/bin/python"; U="$LAB/pkg/tools/t17/t17_util.py"; I="$LAB/runs/t17/inputs"
O="$LAB/runs/t44/$(date -u +%Y%m%dT%H%M%SZ)-cap"; mkdir -p "$O"; echo "$O" > "$LAB/runs/t44/LATEST_CAP"
guard || exit 3
{ git -C "$LAB/src/astral" rev-parse HEAD; git -C "$LAB/src/astral" status --short; sha256sum "$AST"; } > "$O/identity.txt"
ids() { "$PY" -I -c "import json,sys; print(' '.join(map(str, json.load(open(sys.argv[1]))[:int(sys.argv[2])])))" "$I/ids.json" "$1"; }
mem() { nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 200 > "$1" & MP=$!; }
peak() { kill $MP; wait $MP 2>/dev/null; sort -n "$1" | tail -1; }
rc=0
[[ " $PARTS " == *" plain "* ]] && for L in 163840 204800; do
  mem "$O/gen$L.mem"
  ids $L > "$O/p$L.ids"   # @file: a 200K-token prompt exceeds ARG_MAX
  ASTRAL_CTX=$((L + 1024)) "$AST" generate "$A1" 64 "@$O/p$L.ids" > "$O/gen$L.log" 2>&1; r=$?; [ $r = 0 ] || rc=1
  echo "plain $L rc=$r $(grep -E "^prompt .* tok/s" "$O/gen$L.log") peak $(peak "$O/gen$L.mem") MiB"
done | tee "$O/summary.txt"
[[ " $PARTS " == *" spec "* ]] && for c in df2 dsp; do
  d="$MODELS/dflash2"; k=7; [ $c = dsp ] && { d="$CK"; k=6; }
  [ -f "$O/p204800.ids" ] || ids 204800 > "$O/p204800.ids"   # also when the plain part is not run
  mem "$O/spec_$c.mem"
  "$AST" spec-generate "$A1" "$d" $k 256 "@$O/p204800.ids" > "$O/spec_$c.log" 2>&1; r=$?; [ $r = 0 ] || rc=1
  echo "spec $c 204800 rc=$r $(grep -E "^run 1" "$O/spec_$c.log" | grep -o "= [0-9.]* tok/s") | $(grep -o "plain decode [0-9]* tok at [0-9.]* tok/s" "$O/spec_$c.log") | $(grep -o "equals plain greedy for the first [0-9]* / [0-9]*" "$O/spec_$c.log") | peak $(peak "$O/spec_$c.mem") MiB" | tee -a "$O/summary.txt"
done
[[ " $PARTS " == *" needle "* ]] || { guard || exit 3; echo "rc=$rc" | tee -a "$O/summary.txt"; exit $rc; }
"$AST" serve "$A1" --checkpoint "$CK" --no-draft --ctx 205824 --port 8791 > "$O/serve.log" 2>&1 & SP=$!
up=1; for i in $(seq 1 240); do curl -sf localhost:8791/health > /dev/null && { up=0; break; }; kill -0 $SP 2>/dev/null || break; sleep 2; done
if [ $up = 0 ]; then
  mem "$O/needle.mem"
  for cd in ${NEEDLE:-131072:0.1 131072:0.5 131072:0.9 163840:0.1 163840:0.5 163840:0.9 203600:0.1 203600:0.5 203600:0.9}; do
    C=${cd%%:*}; d=${cd#*:}
    key=$((20000 + (C / 1024) * 89 + ${d#0.} * 137))
    t0=$(date +%s.%N); "$PY" -I "$U" needle http://localhost:8791 "$I/corpus.txt" "$I/ids.json" $C $d $key ${NEEDLE_MAX:-1024} "$O/needle_${C}_$d${NEEDLE_WORDING:+_$NEEDLE_WORDING}.json" "${NEEDLE_WORDING:-secret}" >> "$O/needle.jsonl" || rc=1
    echo "$C $d $(awk -v a="$t0" -v b="$(date +%s.%N)" 'BEGIN {print b - a}')" >> "$O/needle_time.txt"
  done
  echo "needle peak $(peak "$O/needle.mem") MiB" | tee -a "$O/summary.txt"
else echo "server did not come up: $(tail -3 "$O/serve.log")" | tee -a "$O/summary.txt"; rc=1; fi
kill $SP 2>/dev/null; wait $SP 2>/dev/null
cat "$O/needle.jsonl" 2>/dev/null | tee -a "$O/summary.txt"
guard || exit 3
echo "rc=$rc" | tee -a "$O/summary.txt"
exit $rc
