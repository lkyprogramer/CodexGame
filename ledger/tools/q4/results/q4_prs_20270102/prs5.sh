#!/usr/bin/env bash
# PRs 109-118 of 2027-01-02: machine code of the kernel-only requests against main; then the gate of the host-only commits
L=$HOME/inkling-lab-v3; cd $L || exit 1
S=$HOME/taskbench/runs/r29_tl2_6.S/STATUS
until grep -q PASS_DONE $S; do [ -e $HOME/taskbench/runs/r29_tl2_6.S ] || exit 1; sleep 30; done; sleep 60
pgrep -f 'astral-q4-.* serve' > /dev/null && { echo "a server still runs"; exit 2; }
source $L/env.sh > /dev/null 2>&1; B=$L/toolchains/cuda-12.8/bin; export PATH=$B:$PATH; cd $L/runs/q4/r29/sass20 || exit 1
printf '%s\n' "main gemv" "main qwen4" "v110 gemv" "v117 gemv" "v114 qwen4" "v118 qwen4" "v109 qwen4" | nice -n 19 xargs -P 4 -L 1 bash -c 'nvcc -cubin -O3 -std=c++17 --expt-relaxed-constexpr -arch=sm_89 -I $0 -o $0.$1.cubin $0/$1.cu > $0.$1.log 2>&1 || { echo BUILD FAILED $0 $1; tail -5 $0.$1.log; }'
for x in "v110 gemv" "v117 gemv" "v114 qwen4" "v118 qwen4" "v109 qwen4"; do set -- $x; echo "== $x"; python3 -IB $L/scratch/conc/sass_cmp.py main.$2.cubin $1.$2.cubin; done | cut -c1-300
echo PRS5_SASS_DONE
