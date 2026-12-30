#!/usr/bin/env bash
# M4c only when rules_tn.txt 1, 3 and 4 and the sameness of rule 2 are met (the ratio does not matter to it). usage: m4c_if.sh <commit>
cd "$HOME/inkling-lab-v3/runs/q4/conc" || exit 1; c=$(echo "$1" | cut -c1-8)
[ "$(tail -1 tn3.status | cut -d' ' -f2)" = TN3_MET ] && tail -1 tn.status | grep -q TN_DONE && grep -q "selftest rc 0" tn.status && grep -q "http rc 0 .*; FAIL 0$" tn.status && [ "$(grep -c '102/102 same' tn_pi.txt)" = 4 ] || { echo "the gate is not met: not started"; exit 1; }
cd ../../.. && bash scratch/conc/m4c.sh "$c"; r=$?
[ $r = 0 ] && python3 -B scratch/conc/thread_overlap.py runs/q4/conc/m4c runs/q4/conc/m4c/capture > runs/q4/conc/m4c/threads.txt 2>&1
exit $r
