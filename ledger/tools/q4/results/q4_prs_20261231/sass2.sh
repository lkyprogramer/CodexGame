#!/usr/bin/env bash
# rules_prs2.txt (2): machine code of the kernel files of four source trees, step by step. CPU only. usage: sass2.sh  (trees in runs/q4/r29/sass2/{main,prs,k83,k80})
L=$HOME/inkling-lab-v3; l=$(tail -1 $L/runs/q4/conc/q4b.status); pgrep -f scratch/conc/chain_q6.sh > /dev/null && case "$l" in *" QX"*" starts") ;; *) echo "timed run: ${l#* }"; exit 2 ;; esac
source "$L/env.sh" > /dev/null 2>&1; B=$L/toolchains/cuda-12.8/bin; export PATH=$B:$PATH; cd $L/runs/q4/r29/sass2 || exit 1; rm -f sum.txt *.cubin *.log
F=$(cd main && ls *.cu | sed 's/\.cu$//'); echo "files" $F
for v in main prs k83 k80; do for f in $F; do echo $v $f; done; done | nice -n 19 ionice -c 3 xargs -P 4 -L 1 bash -c 'nvcc -cubin -O3 -std=c++17 --expt-relaxed-constexpr -arch=sm_89 -I $0 -o $0.$1.cubin $0/$1.cu > $0.$1.log 2>&1 || echo "BUILD FAILED $0 $1"' | tee sum.txt
for p in "main prs" "prs k83" "k83 k80"; do set -- $p; for f in $F; do echo "== $1 -> $2 $f"; python3 -IB $L/scratch/conc/sass_cmp.py $1.$f.cubin $2.$f.cubin; done; done >> sum.txt 2>&1; echo SASS_DONE >> sum.txt; cat sum.txt
