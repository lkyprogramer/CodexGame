#!/usr/bin/env bash
# E-phase calibration (v3.0.424) against the production endpoint (127.0.0.1:18343, the deployed v3.0.423 configuration; one
# sequential client, production keeps serving): evalset F1,F2,F3,NEG seeds 0-19 (420 items, items sha256 e17a51e5...) greedy,
# max_tokens 4096; then seeds 0-4 (105 items) in think mode twice (passes t1, t2) for the run-to-run spread of sampled answers.
# usage (from $LAB): (setsid bash scratch/q4_e_cal.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/e_cal"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
E="$LAB/scratch/evalset"; U=http://127.0.0.1:18343
cd "$Q" || exit 1
python3 -IB "$E/evalset.py" build --family F1,F2,F3,NEG --seeds 0-19 --out "$Q/items.jsonl" > "$Q/build.txt" 2>&1
grep -q e17a51e5c46696164626524c917cf477376d6dba652a4866a0d425a81699628a "$Q/build.txt" || { log "items sha mismatch"; exit 1; }
python3 -IB -c "
import json
with open('$Q/items5.jsonl', 'w') as o:
    for l in open('$Q/items.jsonl'):
        if json.loads(l)['seed'] < 5: o.write(l)
"
log "items $(wc -l < items.jsonl), think subset $(wc -l < items5.jsonl); prod $(systemctl is-active openclaw-qwen38-next.service)"
nice -n 10 python3 -IB "$E/evalset_run.py" $U items.jsonl greedy.jsonl --mode greedy --max-tokens 4096 > greedy.txt 2>&1; log "greedy rc=$?"
for p in t1 t2; do nice -n 10 python3 -IB "$E/evalset_run.py" $U items5.jsonl think_$p.jsonl --mode think --max-tokens 4096 > think_$p.txt 2>&1; log "think $p rc=$?"; done
log "E_CAL_DONE"
