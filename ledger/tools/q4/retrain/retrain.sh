#!/usr/bin/env bash
# One round of retraining the DFlash2 draft on the newest pi sessions; r1 is the round of v3.0.507 (n24/). Every step can be run alone.
# usage (from $LAB): bash scratch/retrain/retrain.sh <round> select <since, UTC day> <first held-out day>   CPU, beside production
#                    bash scratch/retrain/retrain.sh <round> record                                         GPU, production stopped
#                    bash scratch/retrain/retrain.sh <round> train                                          GPU, production stopped
#                    bash scratch/retrain/retrain.sh <round> check                                          CPU: record and train can start (run it before production is stopped)
# select: the sessions that began since that day, at most 40 requests of a session; those of the held-out days marked.
# record: the target answers them again with the recorder binary, in parts of 1,000 requests; the records are joined with prep.py.
#   It starts from run.record.sh, production's run.sh of 12-24, which names every switch: the recorder knows no --preset, and taking a switch
#   away does nothing to a preset's value. The target's weights in it must be production's.
#   The recorder must run with base-swift: a record holds the context rows behind that draft's fc layer, so rows of another draft could not be
#   mixed with those of the earlier rounds.
# train: from the deployed draft, through the six-bit rounding, 2,000 steps, for the expected number of drafts kept. Data: this round's
#   sessions (every other held-out one too), all sessions of the earlier rounds, the public contexts of r1. Saved only when it beats the deployed
#   draft on the held-out half and the public hold-out. Then both are measured on the same text (eval_old.txt, eval_new.txt).
# Nothing here is deployed, and production is neither stopped nor started. STEPS, LIMIT, DEV=cpu are for tests.
set -eu -o pipefail
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB"; umask 077
S=scratch/retrain; DT=data/draft-train; N=${1:?round}; DO=${2:?step}; O=$DT/$N; PY=venv-train/bin/python; BASE=$LAB/$DT/base-swift
REC=runs/q4/bin/astral-q4-cbbdaa39; RUNREC=$LAB/$S/run.record.sh; TARGET="$LAB/models/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; VOCAB="$HOME/qwen4-prod/draft_vocab_freq64k.txt"
CUR="$HOME/qwen4-prod/$(python3 -c 'import json,os;print(json.load(open(os.path.expanduser("~/qwen4-prod/IDENTITY.json")))["draft"])')"
[[ "$N" =~ ^r[0-9a-z]+$ ]] && [ "$N" != r1 ] || { echo "round name"; exit 1; }
for f in "$BASE/model.safetensors" "$CUR/model.safetensors" "$REC" "$VOCAB" $DT/r1/tr/pub_1/req.npy; do [ -e "$f" ] || { echo "missing $f"; exit 1; }; done
can_record() {
  local x o; x=$("$REC" serve-qwen4 --help 2>&1 || true)
  for o in $(grep '^exec ' "$RUNREC" | grep -oE -- '--[a-z-]+'); do grep -q -- "$o " <<< "$x" || { echo "the recorder has no option $o"; return 1; }; done
  v() { sed -n "s#^$2=##p" "$1" | tr -d '"' | sed "s#\$HOME#$HOME#g"; }
  for o in M MODELS IQ OV; do [ "$(v "$RUNREC" $o)" = "$(v "$HOME/qwen4-prod/run.sh" $o)" ] || { echo "$o is not production's"; return 1; }; done
}
case $DO in
check) can_record && $PY -I -c 'import torch, numpy' && [ "$(df --output=avail -BG . | tail -1 | tr -dc 0-9)" -ge 100 ] && echo CHECK_OK ;;
select)
  [ -e "$O" ] && { echo "$O exists"; exit 1; }; mkdir -p "$O"/{cap,rec,tr}
  python3 -IB $S/pick_set.py "$HOME/capture" "$O/cap/pi.jsonl" "${4:?first held-out day}" "$4" --since "${3:?since}" --old 5000 --hold 400 | tee "$O/select.txt"
  python3 -IB - "$O/cap" <<'PY' | tee -a "$O/select.txt"
import json, sys
d, L = sys.argv[1], open(sys.argv[1] + "/pi.jsonl").readlines()
s, part, n, out = [json.loads(l)["s"] for l in L], 0, 0, None
for i, l in enumerate(L):  # a session stays in one part
    if out is None or n >= 1000 and s[i] != s[i - 1]:
        part, n, out = part + 1, 0, open(f"{d}/pi_{part + 1}.jsonl", "w")
    out.write(l)
    n += 1
print("requests", len(L), "parts", part)
PY
  ;;
record)
  [ "$(systemctl is-active openclaw-qwen38-next.service || true)" = inactive ] || { echo "production is running"; exit 1; }
  can_record || exit 1
  for f in "$O"/cap/pi_*.jsonl; do p=$(basename "$f" .jsonl); [ -e "$O/tr/$p/dpr.npy" ] && continue
    G=runs/q4/gov/rec_${N}_$p; rm -rf "$G"
    RUNSH="$RUNREC" bash scratch/gov/gate.sh "rec_${N}_$p" "K|$REC|DDIR=$BASE ASTRAL_Q4_DISTILL=$LAB/$O/rec/$p.bin ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_SESSIONS=1 -ASTRAL_Q4_LAZY -ASTRAL_Q4_LAZY_DRAFT -ASTRAL_Q4_MERGE -ASTRAL_Q4_CAND_AHEAD -ASTRAL_Q4_ROW_MAP -ASTRAL_Q4_DRAFT_TEMP -ASTRAL_Q4_SPEC_SAMPLE_LEAD -ASTRAL_Q4_IDX_FUSE -ASTRAL_Q4_GDN_FUSE -ASTRAL_Q4_ATTN_FUSE -ASTRAL_Q4_DRAFT_ATTN_TC -ASTRAL_Q4_DRAFT_FUSE -ASTRAL_Q4_DRAFT_PAR|dset:$O/cap/$p.jsonl:9000"
    grep -q " K dset rc=0 .* bad 0 " "$G/STATUS" || { echo "recording $p failed: $G"; exit 1; }
    nice $PY -I scratch/draftft/prep.py "$O/rec/$p.bin" "$G/K_dset.jsonl" "$O/tr/$p"; rm -rf "$G"
  done
  echo RECORD_DONE ;;
train)
  if [ "${DEV:-cuda}" = cuda ]; then
    [ "$(systemctl is-active openclaw-qwen38-next.service || true)" = inactive ] || { echo "production is running"; exit 1; }
    guard > "$O/guard.txt" 2>&1 || { echo "guard failed: STOP"; exit 3; }
  fi
  new= newr= old= oldr=
  for d in "$O"/tr/pi_*; do p=$(basename "$d"); new="$new+$d"; newr="$newr+$O/rec/$p.bin"; done
  rm -rf "$O/old"; mkdir "$O/old"
  for q in $DT/r*/tr/pi_*; do r=$(basename "$(dirname "$(dirname "$q")")"); p=$(basename "$q"); [ "$r" = "$N" ] && continue
    m="$O/old/${r}_$p"; mkdir "$m"; for k in seq ctx did dpr; do ln -s "$LAB/$q/$k.npy" "$m/$k.npy"; done
    $PY -I -c 'import numpy as np, sys; r = np.array(np.load(sys.argv[1])); r[:, 4] = 0; np.save(sys.argv[2], r)' "$q/req.npy" "$m/req.npy"  # nothing of an earlier round is held out now
    old="$old+$m"; oldr="$oldr+$DT/$r/rec/$p.bin"
  done
  U=$DT/r1/tr/pub_1+$DT/r1/tr/pub_2; UR=$DT/r1/rec/pub_1.bin+$DT/r1/rec/pub_2.bin
  A="${new#+},$U,${old#+} ${newr#+},$UR,${oldr#+} $BASE $TARGET $VOCAB"; C=4.95,5.89,6.61,6.97,7.36,7.77,8.15,8.61
  E="${new#+},$U ${newr#+},$UR $BASE $TARGET $VOCAB"   # without the earlier rounds, which have no held-out part
  T="scratch/n24/train2.py"; L="--limit ${LIMIT:-1200}"
  rm -rf "$O/draft"  # a draft of an earlier try must not pass for this one's
  $PY -I $T $E "$O/none" --init "$CUR" --eval-only --half --ms 5.3,0.46 --cost $C $L --quant 6 > "$O/eval_old.txt" 2>&1
  python3 -IB - $T "$O/train3.py" <<'PY'   # train2.py that skips data sets of weight 0 when it measures, stops at a loss or gradient that is not finite, saves whole files, prints its peak memory
import sys
s, a = open(sys.argv[1]).read(), "        for i, name in enumerate(dirs):\n"
assert s.count(a) == 1
s = s.replace(a, a + "            if not k[i]:\n                continue\n")
for old, new in (
    ("            nn.utils.clip_grad_norm_(net.parameters(), 1.0)\n", "            nn.utils.clip_grad_norm_(net.parameters(), 1.0, error_if_nonfinite=True)\n"),
    ("            loss.backward()\n", "            assert math.isfinite(loss.item()), f'loss at step {step}'\n            loss.backward()\n"),
    ('                    save(a.out + "/model.safetensors", net.export(fc), {"format": "pt"})\n', '                    save(a.out + "/model.tmp", net.export(fc), {"format": "pt"})\n                    os.replace(a.out + "/model.tmp", a.out + "/model.safetensors")\n'),
    ("            if step >= a.steps:\n                break\n", "            if step >= a.steps:\n                print('peak MiB', torch.cuda.max_memory_allocated() >> 20 if dev == 'cuda' else 0, 'reserved', torch.cuda.max_memory_reserved() >> 20 if dev == 'cuda' else 0, flush=True)\n                break\n"),
):
    assert s.count(old) == 1, old
    s = s.replace(old, new)
open(sys.argv[2], "w").write(s)
PY
  $PY -I "$O/train3.py" $A "$O/draft" --init "$CUR" --ms 5.3,0.46 --every ${EVERY:-500} $L --qat 6 --steps ${STEPS:-2000} --lr 1.5e-5 --batch 8 --direct 1 --ce 0.3 \
    --weigh 0.67,0.33,0 --frac 1,0.5,0.5 --half > "$O/train.txt" 2>&1
  if [ -e "$O/draft/model.safetensors" ]; then
    $PY -I $T $E "$O/none" --init "$O/draft" --eval-only --half --ms 5.3,0.46 --cost $C $L --quant 6 > "$O/eval_new.txt" 2>&1
    sha256sum "$O/draft/model.safetensors" | cut -c1-64 | tee "$O/draft.sha256"
  else echo "no step beat the deployed draft"; fi
  [ "${DEV:-cuda}" = cuda ] && { guard >> "$O/guard.txt" 2>&1 || { echo "guard failed: STOP"; exit 3; }; }
  for f in "$O"/eval_old.txt "$O"/eval_new.txt; do [ -e "$f" ] && { echo "== $f"; awk '/^rounded/{p=1} p' "$f" | grep -E "held out of|cut 0.35: [0-9.]+ ms" | sed -E 's#(held out of) .*/tr/(pi|pub)_.*#\1 \2#'; }; done
  echo TRAIN_DONE ;;
*) echo "step?"; exit 1 ;;
esac
