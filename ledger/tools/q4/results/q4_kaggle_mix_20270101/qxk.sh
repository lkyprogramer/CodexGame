#!/usr/bin/env bash
# rules_kg1.txt (5): the mixes chosen from the Kaggle sweep, measured on our own sequences beside EG and Z10 of QX3/QX5. usage: qxk.sh NAME=SPEC ...
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
cd "$LAB" || exit 1; O=$LAB/runs/q4/conc/qx3; K=$LAB/runs/q4/conc/qx2k; Q=$LAB/models/qwen4/qx2; st() { echo "$(date -u +%FT%TZ) $*" >> $O/STATUS; }
[ "$(cat runs/q4/.gpu-maintenance/owner)" = r29 ] && [ "$(systemctl is-active openclaw-qwen38-next.service)" = inactive ] || { st "not mine, or production runs"; exit 1; }
guard > $O/guard0_qxk.txt 2>&1 || { st "guard STOP"; exit 3; }
export LD_LIBRARY_PATH=$LAB/toolchains/cuda-12.8/lib:$LD_LIBRARY_PATH
one() {
  [ -s $O/$1.ok ] && return 0; mkdir -p $Q/h; ln -sf $Q/ngram-iq4nl.gguf $Q/h/m-00002-of-00002.gguf; rm -f $Q/h/m-00001-of-00002.gguf*
  venv-q4/bin/python -B scratch/qx2/mk.py $Q/h/m-00001-of-00002.gguf "$2" > $O/$1.mem 2>&1 || { st "$1 build failed"; return 1; }
  QX2_ARGS="-b 2048 -ub 2048 -fa on -t 16 --no-warmup -ngl 99" build/qx2-kl/qx2-kl test $Q/h/m-00001-of-00002.gguf $K/jobs.jsonl $K/q8.bin $O/$1.jsonl > $O/$1.log 2>&1; local r=$?
  st "$1 rc $r $(cat $O/$1.mem)"; rm -f $Q/h/m-00001-of-00002.gguf; [ $r = 0 ] && echo ok > $O/$1.ok || { mv $O/$1.jsonl $O/$1.bad 2> /dev/null; return 1; }
}
for a in "$@"; do n=$(cut -d= -f1 <<< "$a"); s=$(cut -d= -f2 <<< "$a"); one "$n" "$s" || exit 4; done
python3 -IB scratch/qx2/qx3_sum.py $O > $O/sum_qxk.txt 2>&1; st "qxk sum rc $?"
guard > $O/guard1_qxk.txt 2>&1 || { st "guard STOP"; exit 3; }; st QXK_DONE
