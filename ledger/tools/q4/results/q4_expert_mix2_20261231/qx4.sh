#!/usr/bin/env bash
# rules_qx4.txt and rules_qx4b.txt, a queue item (writes beside the files of QX3, which it needs). A file is built, measured and deleted, one after another; what is measured already is skipped.
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
cd "$LAB" || exit 1; O=$LAB/runs/q4/conc/qx3; K=$LAB/runs/q4/conc/qx2k; Q=$LAB/models/qwen4/qx2; mkdir -p $O; chmod 700 $O; st() { echo "$(date -u +%FT%TZ) $*" >> $O/STATUS; }
[ "$(cat runs/q4/.gpu-maintenance/owner)" = r29 ] && [ "$(systemctl is-active openclaw-qwen38-next.service)" = inactive ] || { st "not mine, or production runs"; exit 1; }
guard > $O/guard0_qx4.txt 2>&1 || { st "guard STOP"; exit 3; }
export LD_LIBRARY_PATH=$LAB/toolchains/cuda-12.8/lib:$LD_LIBRARY_PATH
one() { # name spec more
  [ -s $O/$1.ok ] && return 0; mkdir -p $Q/h; ln -sf $Q/ngram-iq4nl.gguf $Q/h/m-00002-of-00002.gguf; rm -f $Q/h/m-00001-of-00002.gguf*
  venv-q4/bin/python -B scratch/qx2/mk.py $Q/h/m-00001-of-00002.gguf "$2" > $O/$1.mem 2>&1 || { st "$1 build failed"; return 1; }
  QX2_ARGS="-b 2048 -ub 2048 -fa on -t 16 --no-warmup -ngl 99 $3" build/qx2-kl/qx2-kl test $Q/h/m-00001-of-00002.gguf $K/jobs.jsonl $K/q8.bin $O/$1.jsonl > $O/$1.log 2>&1; local r=$?
  st "$1 rc $r $(cat $O/$1.mem)"; rm -f $Q/h/m-00001-of-00002.gguf; [ $r = 0 ] && echo ok > $O/$1.ok || { mv $O/$1.jsonl $O/$1.bad 2> /dev/null; return 1; }
}
Z=g:0-39,u:0-7,u:8-15:gu,u:32-39:gu; F=$Z,n:8-15:d,n:32-39:d,n:16-31
C='-ot blk\.(1[6-9]|2[0-3])\.ffn_(gate|up|down)_exps=CPU' # NVFP4 is stored as Q8_0 here, too large for the card with this many layers of it
one Z6 $F "$C" && one Z7 $F,g:30-34 "$C" && st Z67_DONE || exit 4
python3 -IB scratch/qx2/qx3_sum.py $O > $O/sum_qx4b.txt 2>&1
one Z0 $Z && one Z1 $Z,n:20-24 && one Z2 $Z,n:20-29 "$C" && one Z3 $Z,n:15-29 "$C" && one Z4 $Z,n:16-31:d && one Z5 $Z,n:16-31:d,n:20-24 || exit 4
python3 -IB scratch/qx2/qx3_sum.py $O > $O/sum_qx4.txt 2>&1; st "qx4 sum rc $?"
guard > $O/guard1_qx4.txt 2>&1 || { st "guard STOP"; exit 3; }; st QX4_DONE
