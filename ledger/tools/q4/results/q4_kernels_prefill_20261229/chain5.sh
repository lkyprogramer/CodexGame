#!/usr/bin/env bash
# r29: the second replay window (rules3.txt), after chain4. usage: chain5.sh <binary B>
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
cd "$LAB" || exit 1; R=$LAB/runs/q4/r29; A=$LAB/runs/q4/bin/astral-q4-37de8010; B=$(realpath -e "$1") || exit 1; SET=$HOME/taskbench/runs/replay/set_v1.jsonl; D=$R/replay_x
X="ASTRAL_Q4_ATTN_SHARE=1 ASTRAL_Q4_COMB_RMS=1 ASTRAL_Q4_IQ_NO_F16=both ASTRAL_Q4_PF_LAST_STATE=1"
st() { echo "$(date -u +%FT%TZ) $*" >> "$R/chain5.status"; }
until grep -qE 'CHAIN4_DONE' $R/chain4.status 2> /dev/null; do pgrep -f 'r29/chain4.sh|chain4.sh /home' > /dev/null || { sleep 20; break; }; sleep 15; done; sleep 20
grep -qi 'stop before\|near rc 3' $R/chain4.status && { st "chain4 stopped"; exit 3; }
[ "$(systemctl is-active openclaw-qwen38-next.service)" = inactive ] && [ "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits)" -lt 1024 ] || { st "busy"; exit 1; }
guard > $R/guard_x.txt 2>&1 || { st "guard STOP"; exit 3; }
touch "$HOME/taskbench/QUIET"; trap 'rm -f "$HOME/taskbench/QUIET"' EXIT
bash scratch/taskbench/tb_replay.sh "$D" "$SET" "B|$B|-|$X" "A|$A|-|" "A|$A|-|" "B|$B|-|$X" > "$D.log" 2>&1; st "replay rc $?"
C="python3 -IB scratch/taskbench/tb_replay.py cmp"
{ $C $D/2.A.jsonl $D/3.A.jsonl "$SET"; $C $D/1.B.jsonl $D/4.B.jsonl "$SET"; $C $D/2.A.jsonl,$D/3.A.jsonl $D/1.B.jsonl,$D/4.B.jsonl "$SET"; } > $D.txt 2>&1
guard > $R/guard_x_after.txt 2>&1 || { st "guard STOP"; exit 3; }; st CHAIN5_DONE
