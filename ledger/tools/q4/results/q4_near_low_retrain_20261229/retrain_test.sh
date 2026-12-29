#!/usr/bin/env bash
# r29: the repaired draft retraining, record and train end to end on 48 requests of round r1 (round name rtest), after chain7
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
cd "$LAB" || exit 1; umask 077; R=$LAB/runs/q4/r29; O=data/draft-train/rtest; st() { echo "$(date -u +%FT%TZ) $*" >> $R/chain8.status; }
while ps -eo cmd | grep -q '^bash chain[67][.]sh'; do sleep 10; done; sleep 15
grep -q CHAIN7_DONE $R/chain7.status || { st "chain7 did not end well"; exit 1; }
[ -e $O ] && { st "$O exists"; exit 1; }
mkdir -p $O/{cap,rec,tr}
python3 -IB - $O/cap/pi_1.jsonl <<'P'
import glob, json, sys
n = {True: 0, False: 0}
with open(sys.argv[1], "w") as o:
    for f in sorted(glob.glob("data/draft-train/r1/cap/pi_[0-9].jsonl")):
        for l in open(f):
            h = json.loads(l)["hold"]
            if n[h] < 24 and len(l) < 60000: n[h] += 1; o.write(l)
print(n)
P
bash scratch/retrain/retrain.sh rtest check > $R/rtest_check.txt 2>&1; st "check rc $?"
bash scratch/retrain/retrain.sh rtest record > $R/rtest_record.txt 2>&1; rc=$?; st "record rc $rc"
[ $rc = 0 ] && { STEPS=4 EVERY=4 LIMIT=40 bash scratch/retrain/retrain.sh rtest train > $R/rtest_train.txt 2>&1; st "train rc $?"; cp $O/train.txt $R/rtest_train3.txt; }
st CHAIN8_DONE