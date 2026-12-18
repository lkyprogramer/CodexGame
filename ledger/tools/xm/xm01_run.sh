#!/usr/bin/env bash
# XM-01 (xm00_contract.json with XM-00b): Inkling A1 baseline on the v1 plan, committed before it runs.
#   1. identity: prefill logits (dump-final-logits on the tools/k22/a2_flip.sh manifests, f16 and kv8) of MAIN (the
#      main executable) and XB (the q4-m0 scorer) must be byte-identical, else BLOCKED and nothing is scored;
#   2. E1 with profiles inkling/A1/kv8 and inkling/A1/f16 (exact per-token nll; xm_run.py runs xm.py verify);
#   3. E3 with the same two profiles, 5 rounds each, nothing else on the card.
# guard before and after each phase (exit 3 = stop and notify).  usage: xm01_run.sh MAIN XB COMMIT
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd) || exit 1
MAIN=${1:?main executable}; XB=${2:?scorer executable}; COMMIT=${3:?scorer commit}
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; TOK="$MODELS/inkling-native/tokenizer.json"
PY="$LAB/venv-convert/bin/python"; PLAN="$TOOLS/xm/v1"; CORPUS="$LAB/runs/xm/corpus_v1"
O="$LAB/runs/xm/xm01_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" && echo "$O" > "$LAB/runs/xm/LATEST_XM01" || exit 1
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$O/STATUS"; }
[ -x "$MAIN" ] && [ -x "$XB" ] || { log "missing executable"; exit 1; }
guard > "$O/guard_before.txt" 2>&1 || { log "guard rc=3"; exit 3; }
ASHA=$(sha256sum "$A1" | cut -c1-64)
{ sha256sum "$MAIN" "$XB" "$TOK" "$TOOLS/xm/xm01_run.sh" "$TOOLS/xm/xm_run.py" "$TOOLS/xm/xm.py" "$TOOLS/xm/xm00_contract.json" "$PLAN/plan.json";
  echo "A1 $ASHA"; echo "commit $COMMIT"; date -u +%FT%TZ; } > "$O/identity.txt"
"$LAB/venv/bin/python" -I - "$LAB/runs/t17/inputs/ids.json" "$O" <<'E'
import json, sys
ids = json.load(open(sys.argv[1]))
def line(name, lens, n):
    return name + "\t" + ",".join(map(str, lens)) + "\t" + " ".join(map(str, ids[:n]))
open(sys.argv[2] + "/m_f16.tsv", "w").write(line("f16", [2048, 4097, 32768, 65536], 65536) + "\n")
open(sys.argv[2] + "/m_kv8.tsv", "w").write(line("kv8", [65537, 130944, 200704], 200704) + "\n")
E
U=(env -u ASTRAL_F16ACC -u ASTRAL_ATTN_F16ACC -u ASTRAL_ATTN_QK -u ASTRAL_ATTN_Q -u ASTRAL_KV8 -u ASTRAL_TMAX -u ASTRAL_Q8_GROUP -u ASTRAL_Q8_MMA4 -u ASTRAL_Q8_MMA4_MIN -u ASTRAL_SAMPLE)
for mode in f16 kv8; do
  m=X=1; [ $mode = kv8 ] && m=ASTRAL_KV8=1
  for a in main xm; do
    b=$MAIN; [ $a = xm ] && b=$XB
    mkdir -p "$O/as_${mode}_$a"
    "${U[@]}" $m ASTRAL_DUMP_KINDS=prefill timeout 1200 "$b" dump-final-logits "$A1" "$O/m_${mode}.tsv" "$O/as_${mode}_$a" > "$O/as_${mode}_$a.log" 2>&1
    echo "$mode $a rc=$?"
  done
  n=0; bad=0
  for f in "$O/as_${mode}_main"/*.f32; do [ -e "$f" ] || continue; n=$((n + 1)); cmp -s "$f" "$O/as_${mode}_xm/$(basename "$f")" || bad=$((bad + 1)); done
  echo "ident $mode: $n files, $bad differ"
done > "$O/ident.txt" 2>&1; cat "$O/ident.txt" >> "$O/STATUS"
find "$O" -mindepth 2 -maxdepth 2 -path "$O/as_*" -name '*.f32' -delete; rmdir "$O"/as_f16_* "$O"/as_kv8_* 2>/dev/null
if ! grep -qE '^ident f16: 4 files, 0 differ$' "$O/ident.txt" || ! grep -qE '^ident kv8: 3 files, 0 differ$' "$O/ident.txt"; then
  log "BLOCKED: the scorer's prefill logits differ from the main executable's"; exit 1
fi
guard > "$O/guard_mid.txt" 2>&1 || { log "guard rc=3"; exit 3; }
for prof in kv8 f16; do
  "$PY" -I "$TOOLS/xm/xm_run.py" run "$PLAN" "$CORPUS" "$TOK" "$A1" "$XB" "$O/e1_$prof.jsonl" --suite e1 --profile "inkling/A1/$prof" \
    --commit "$COMMIT" --asset-sha "$ASHA" > "$O/e1_$prof.log" 2>&1
  log "e1 $prof rc=$? $(tail -1 "$O/e1_$prof.log")"
  guard > "$O/guard_e1_$prof.txt" 2>&1 || { log "guard rc=3"; exit 3; }
done
for prof in kv8 f16; do
  "$PY" -I "$TOOLS/xm/xm_run.py" run "$PLAN" "$CORPUS" "$TOK" "$A1" "$XB" "$O/e3_$prof.jsonl" --suite e3 --profile "inkling/A1/$prof" \
    --commit "$COMMIT" --asset-sha "$ASHA" --rounds 5 > "$O/e3_$prof.log" 2>&1
  log "e3 $prof rc=$? $(tail -1 "$O/e3_$prof.log")"
done
guard > "$O/guard_after.txt" 2>&1 || { log "guard rc=3"; exit 3; }
log DONE
