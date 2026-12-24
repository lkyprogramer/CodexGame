#!/usr/bin/env bash
# usage: capture.sh <draft dir> <tag> <part ...>: records of the target's text for the draft's training, one server a part; between parts it waits
# while runs/q4/n24/hold_gpu exists (other gates).
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1; N=runs/q4/n24; D=$1; tag=$2; shift 2
K=runs/q4/bin/astral-q4-cbbdaa39; mkdir -p $N/rec; chmod 700 $N/rec
for p in "$@"; do
  while [ -e $N/hold_gpu ] || [ "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)" -ge 1024 ]; do sleep 5; done
  bash scratch/n24/gate.sh "cap_${tag}_$p" "K|$K|DDIR=$D ASTRAL_Q4_DISTILL=$LAB/$N/rec/$p.bin -ASTRAL_Q4_LAZY -ASTRAL_Q4_LAZY_DRAFT -ASTRAL_Q4_MERGE -ASTRAL_Q4_CAND_AHEAD -ASTRAL_Q4_ROW_MAP -ASTRAL_Q4_DRAFT_TEMP -ASTRAL_Q4_SPEC_SAMPLE_LEAD ASTRAL_Q4_SESSIONS=1|dset:$N/cap/$p.jsonl:9000"
  chmod 600 $N/rec/$p.bin
done
echo CAPTURE_DONE
