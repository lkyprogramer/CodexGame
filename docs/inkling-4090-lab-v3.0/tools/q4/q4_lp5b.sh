#!/usr/bin/env bash
# LP-5 recompute (v3.0.452, cap-7 runs v3.0.453): lp5_oracle.py after the indexing fix, on the same 9 archived trajectories as v3.0.440 (CPU only).
# Step 1 (indexing fix only, before the cost fix): --anchor-only reproduced v3.0.440's oracle.txt line for line (the archived
# file only lacks the final newline). This run has both fixes: --anchor-only (old indexing, new cost) and the fixed indexing,
# each also on the m4bd L_204800_kad trajectory (doc_204800, 256 tokens) as an extra sample.
set -u
LAB=$HOME/inkling-lab-v3; J=$LAB/scratch/lp5; G=$LAB/runs/queue_20261207g; R0=$LAB/runs/q4/l0_w1; O=$LAB/runs/q4/lp5b; mkdir -p $O
PY="nice -n 19 python3 -IB $LAB/scratch/lp5_oracle_v452.py"
A="$J/P_doc_8192_B61.json:$R0/doc_8192.ids $J/P_doc_32768_B61.json:$G/doc_32768.ids $J/P_doc_204800_B61.json:$R0/doc_204800.ids"
A="$A $J/P_zh_8192_B1.json:$R0/doc_8192.ids $J/P_rs_8192_B1.json:$R0/doc_8192.ids"
for p in a1 a2 a3 l; do A="$A $J/S_${p}_kad.json:$G/$p.ids"; done
$PY --selftest > $O/selftest.txt 2>&1; echo "selftest rc=$?"
$PY --anchor-only $A $LAB/runs/q4/m4bd_smoke/L_204800_kad.json:$G/doc_204800.ids > $O/oracle_anchor_only.txt 2>&1; echo "anchor-only rc=$?"
$PY $A $LAB/runs/q4/m4bd_smoke/L_204800_kad.json:$G/doc_204800.ids > $O/oracle.txt 2>&1; echo "fixed rc=$?"
# v3.0.453: the feasible cap 7 on the 7 v3.0.440 trajectories, and the production request log (aggregates only; the log is user
# traffic and stays on this machine) with the cap-7 policy
$PY --cap7 $A > $O/cap7.txt 2>&1; echo "cap7 rc=$?"
nice -n 19 python3 -IB $LAB/scratch/lp5_selfrep.py $HOME/qwen4-prod/logs/requests.jsonl > $O/selfrep.txt 2>&1; echo "selfrep rc=$?"
