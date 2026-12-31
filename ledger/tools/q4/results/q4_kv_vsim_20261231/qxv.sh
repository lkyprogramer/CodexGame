#!/usr/bin/env bash
# rules_qxv.txt, a queue item. usage: qxv.sh <binary name> <sha first 16>. rc 3 = driver guard, 4 = not ready or failed
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
cd "$LAB" || exit 1; O=$LAB/runs/q4/conc/qxv; mkdir -p $O; chmod 700 $O; st() { echo "$(date -u +%FT%TZ) $*" >> $O/STATUS; }
B=$LAB/runs/q4/bin/$1; [ -x "$B" ] && [ "$(sha256sum "$B" | cut -c1-16)" = "$2" ] || { st "no such binary"; exit 4; }
[ "$(cat runs/q4/.gpu-maintenance/owner)" = r29 ] && [ "$(systemctl is-active openclaw-qwen38-next.service)" = inactive ] || { st "not mine, or production runs"; exit 1; }
guard > $O/guard0.txt 2>&1 || { st "guard STOP"; exit 3; }
[ -s $O/L.jsonl ] || { python3 -IB scratch/qx2/pick_long.py $O/L.tmp > $O/pick.txt 2>&1 && mv $O/L.tmp $O/L.jsonl; } || { st "pick failed"; exit 4; }
ln -sf $LAB/runs/q4/conc/qx2k/jobs.jsonl $O/S.jsonl
for v in $(compgen -v ASTRAL_); do unset "$v"; done
# the preset's numerics; what only the server or the decode path uses stays off, alike in every arm
while IFS= read -r l; do case $l in ASTRAL_Q4_LAZY*|ASTRAL_Q4_GRAPH=*|ASTRAL_Q4_KV*|ASTRAL_Q4_DRAFT*|ASTRAL_Q4_SESSIONS*|ASTRAL_Q4_*PARK=*|ASTRAL_Q4_PREFIX*|ASTRAL_Q4_REUSE*|ASTRAL_Q4_PAR=*|ASTRAL_Q4_MERGE=*|ASTRAL_Q4_LOOKUP=*|ASTRAL_SCHED=*|ASTRAL_RESPONSES=*|ASTRAL_Q4_THINKING*) ;; ASTRAL_*=*) export "$l";; esac; done < <("$B" settings qwen4-rtx4090@3)
M=$LAB/models/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac
export ASTRAL_Q4_EXPERTS_GGUF=$LAB/models/qwen4/mix/experts-z10.gguf ASTRAL_Q4_OVERLAY=$LAB/models/qwen4/swift-attn-overlay@b4be5d4 ASTRAL_Q4_DRAFT_VOCAB=$HOME/qwen4-prod/draft_vocab_freq64k.txt
env | grep ^ASTRAL_ | sort > $O/env.txt
one() { # name set out settings...
  local n=$1 s=$2 o=$3; shift 3; [ -s $O/$n.$s.ok ] && return 0
  env "$@" "$B" qwen4-kl "$M" $O/$s.jsonl $O/ref.$s.bin "$o" > $O/$n.$s.log 2>&1; local r=$?; st "$n $s rc $r $(tail -1 $O/$n.$s.log | cut -c1-160)"; [ $r = 0 ] && echo ok > $O/$n.$s.ok; return $r; }
for s in S L; do
  one ref $s write-ref ASTRAL_Q4_KV=f16 || exit 4
  one fp8 $s $O/fp8.$s.jsonl ASTRAL_Q4_KV=fp8 || exit 4
  for v in v4 v3 v3h; do one $v $s $O/$v.$s.jsonl ASTRAL_Q4_KV=fp8 ASTRAL_Q4_KV_VSIM=$v || exit 4; done
  one fp8b $s $O/fp8b.$s.jsonl ASTRAL_Q4_KV=fp8 || exit 4
done
python3 -IB scratch/qx2/kv_sum.py $O > $O/sum.txt 2>&1; st "sum rc $?"
guard > $O/guard1.txt 2>&1 || { st "guard STOP"; exit 3; }; st QXV_DONE
