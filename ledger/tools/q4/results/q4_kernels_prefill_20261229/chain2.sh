#!/usr/bin/env bash
# r29, after chain1 and the kernel try-outs: the rest of step 1 (HTTP gate, http_check2, replay A B B A). usage: chain2.sh <binary B> <tag> [NAME=VALUE ...] (the switches of B)
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
cd "$LAB" || exit 1; R=$LAB/runs/q4/r29; A=$LAB/runs/q4/bin/astral-q4-37de8010; B=$(realpath -e "$1") || exit 1; T=$2; shift 2; X="$*"; SET=$HOME/taskbench/runs/replay/set_v1.jsonl; D=$R/replay_$T
st() { echo "$(date -u +%FT%TZ) $T $*" >> "$R/chain2.status"; }
[ "$(cat runs/q4/.gpu-maintenance/owner)" = r29 ] && [ "$(systemctl is-active openclaw-qwen38-next.service)" = inactive ] && [ ! -e "$D" ] || { st "not mine"; exit 1; }
guard > $R/guard_$T.txt 2>&1 || { st "guard STOP"; exit 3; }
bash scratch/gov/http.sh r29$T "$B" "$HOME/qwen4-prod/draft/dflash2-ft-d2f2892f" $X > /dev/null 2>&1; H=runs/q4/gov/r29$T; st "http gate: $(grep "gate rc" $H/WRAP.txt); steps rc=0: $(grep -c "step .* rc=0" $H/http.txt) of $(grep -c "step .* rc=" $H/http.txt); $(grep "all steps" $H/http_sum.txt); PASS $(cat $H/http.txt $H/http_sum.txt | grep -c PASS) FAIL $(cat $H/http.txt $H/http_sum.txt | grep -c FAIL)"
touch "$HOME/taskbench/QUIET"; trap 'rm -f "$HOME/taskbench/QUIET"' EXIT
bash scratch/taskbench/tb_replay.sh "$D" "$SET" "A|$A|-|" "B|$B|-|$X" "B|$B|-|$X" "A|$A|-|" > "$D.log" 2>&1; st "replay rc $?"
C="python3 -IB scratch/taskbench/tb_replay.py cmp"
{ $C $D/1.A.jsonl $D/4.A.jsonl "$SET"; $C $D/2.B.jsonl $D/3.B.jsonl "$SET"; $C $D/1.A.jsonl,$D/4.A.jsonl $D/2.B.jsonl,$D/3.B.jsonl "$SET"; } > $D.txt 2>&1
guard > $R/guard_${T}_after.txt 2>&1 || { st "guard STOP"; exit 3; }; st "CHAIN2_DONE $T"
