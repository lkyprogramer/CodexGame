#!/usr/bin/env bash
# r29: every gate of rules1.txt step 1 and rules2.txt on the final binary with the four switches of qwen4-rtx4090@2. usage: chain3.sh <binary> <tag>
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
cd "$LAB" || exit 1; R=$LAB/runs/q4/r29; B=$(realpath -e "$1") || exit 1; T=$2; X="ASTRAL_Q4_ATTN_SHARE=1 ASTRAL_Q4_COMB_RMS=1 ASTRAL_Q4_IQ_NO_F16=both ASTRAL_Q4_PF_LAST_STATE=1"
st() { echo "$(date -u +%FT%TZ) $*" >> "$R/chain3.status"; }
cd "$LAB"; "$B" selftest > $R/selftest_$T.txt 2>&1; st "selftest rc $? $(tail -1 $R/selftest_$T.txt)"
bash scratch/gov/gate.sh r29$T.g "c1|$B|$X|pi,par4,ref" > /dev/null 2>&1; st "gate rc $?"
bash $R/chain2.sh "$B" $T $X; st "chain2 rc $?"; st CHAIN3_DONE
