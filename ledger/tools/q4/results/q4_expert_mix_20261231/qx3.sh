#!/usr/bin/env bash
# rules_qx3.txt, a queue item. A file is built, measured and deleted, one after another; what is measured already is skipped.
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
cd "$LAB" || exit 1; O=$LAB/runs/q4/conc/qx3; K=$LAB/runs/q4/conc/qx2k; Q=$LAB/models/qwen4/qx2; mkdir -p $O; chmod 700 $O; st() { echo "$(date -u +%FT%TZ) $*" >> $O/STATUS; }
[ "$(cat runs/q4/.gpu-maintenance/owner)" = r29 ] && [ "$(systemctl is-active openclaw-qwen38-next.service)" = inactive ] || { st "not mine, or production runs"; exit 1; }
guard > $O/guard0.txt 2>&1 || { st "guard STOP"; exit 3; }
export LD_LIBRARY_PATH=$LAB/toolchains/cuda-12.8/lib:$LD_LIBRARY_PATH
one() { # name spec more
  [ -s $O/$1.ok ] && return 0; mkdir -p $Q/h; ln -sf $Q/ngram-iq4nl.gguf $Q/h/m-00002-of-00002.gguf; rm -f $Q/h/m-00001-of-00002.gguf*
  venv-q4/bin/python -B scratch/qx2/mk.py $Q/h/m-00001-of-00002.gguf "$2" > $O/$1.mem 2>&1 || { st "$1 build failed"; return 1; }
  QX2_ARGS="-b 2048 -ub 2048 -fa on -t 16 --no-warmup -ngl 99 $3" build/qx2-kl/qx2-kl test $Q/h/m-00001-of-00002.gguf $K/jobs.jsonl $K/q8.bin $O/$1.jsonl > $O/$1.log 2>&1; local r=$?
  st "$1 rc $r $(cat $O/$1.mem)"; rm -f $Q/h/m-00001-of-00002.gguf; [ $r = 0 ] && echo ok > $O/$1.ok || { mv $O/$1.jsonl $O/$1.bad 2> /dev/null; return 1; }
}
one EG g:0-39 && one EU u:0-39 && one EX x:0-39 && one EN n:0-39 "--n-cpu-moe 26" || exit 4
python3 -IB scratch/qx2/qx3_sum.py $O > $O/sum_a.txt 2>&1; st "part a done"
for k in 0 1 2 3 4 5 6 7; do a=$((k * 5)); one N$k g:0-39,n:$a-$((a + 4)) && one U$k g:0-39,u:$a-$((a + 4)) || exit 4; done
python3 -IB scratch/qx2/qx3_sum.py $O > $O/sum_b.txt 2>&1 || { st "sum failed"; exit 4; }
one M10 "$(sed -n 's/^MIX 1.0 \([^ ]*\).*/\1/p' $O/sum_b.txt)" && one M22 "$(sed -n 's/^MIX 2.2 \([^ ]*\).*/\1/p' $O/sum_b.txt)" || exit 4
python3 -IB scratch/qx2/qx3_sum.py $O > $O/sum.txt 2>&1; st "sum rc $?"
guard > $O/guard1.txt 2>&1 || { st "guard STOP"; exit 3; }; st QX3_DONE
