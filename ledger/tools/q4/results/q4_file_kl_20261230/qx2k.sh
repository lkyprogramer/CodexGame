#!/usr/bin/env bash
# QX2-K, a queue item. rules_qx2k.txt. rc 3 = driver guard, 4 = files not there or build failed
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
cd "$LAB" || exit 1; O=runs/q4/conc/qx2k; mkdir -p $O; chmod 700 $O; S=$O/STATUS; st() { echo "$(date -u +%FT%TZ) $*" >> $S; }
st "waits for the files"; for i in $(seq 1 480); do grep -q ALL_DONE runs/q4/conc/qx2_dl.status && break; grep -q STOPPED runs/q4/conc/qx2_dl.status && { st "download stopped"; exit 4; }; sleep 30; done
grep -q ALL_DONE runs/q4/conc/qx2_dl.status || { st "files late"; exit 4; }
T=$PWD/toolchains/cuda-12.8; B=$PWD/build/qx2-kl; export CUDA_HOME=$T PATH=$T/bin:$PATH
[ -x $B/qx2-kl ] || { cmake -S scratch/qx2 -B $B -G Ninja -DLLAMA_SRC=$HOME/glimmer/llama.new -DCMAKE_BUILD_TYPE=Release -DGGML_CUDA=ON -DCMAKE_CUDA_COMPILER=$T/bin/nvcc -DCUDAToolkit_ROOT=$T -DCMAKE_CUDA_ARCHITECTURES=89 -DGGML_NATIVE=ON -DLLAMA_BUILD_COMMIT=3e09b63 -DLLAMA_BUILD_NUMBER=1 -DCMAKE_BUILD_RPATH=$T/lib && cmake --build $B -j 20 --target qx2-kl; } > $O/build.txt 2>&1 || { st "build failed"; exit 4; }
[ -s $O/jobs.jsonl ] || python3 -IB scratch/qx2/pick.py $O/jobs.jsonl > $O/pick.txt || { st "pick failed"; exit 4; }
D=$PWD/models/qwen4/qx2; G=$(echo models/qwen4/ista-gsq-rco-gguf@44ffdcf/*IQ3_S-00001*.gguf)
link() { mkdir -p $D/$1; ln -sf "$2" $D/$1/m-00001-of-00002.gguf; ln -sf $D/ngram-iq4nl.gguf $D/$1/m-00002-of-00002.gguf; }
link g $PWD/$G; link u $D/ud-iq3s-1.gguf; link x $D/gsq-q3kxl-1.gguf; link q8 $D/q8-1.gguf
[ "$(cat runs/q4/.gpu-maintenance/owner)" = r29 ] || { st "not mine"; exit 1; }; [ "$(systemctl is-active openclaw-qwen38-next.service)" = inactive ] || { st "production not stopped"; exit 1; }
guard > $O/guard0.txt 2>&1 || { st "guard STOP"; exit 3; }
C="-b 2048 -ub 2048 -fa on -t 16 --no-warmup"
run() { local n=$1 m=$2 a=$3; shift 3; st "$n starts"; QX2_ARGS="$C $a" $B/qx2-kl "$@" > $O/$n.log 2>&1; local r=$?; st "$n rc $r"; return $r; }
[ -s $O/q8.ok ] || { run q8 q8 "-ngl 99 --n-cpu-moe 26" ref $D/q8/m-00001-of-00002.gguf $O/jobs.jsonl $O/q8.bin && echo ok > $O/q8.ok; } || exit 4
for n in g u x g2; do m=${n%2}; run $n $m "-ngl 99" test $D/$m/m-00001-of-00002.gguf $O/jobs.jsonl $O/q8.bin $O/$n.jsonl || exit 4; done
python3 -IB scratch/qx2/kl_sum.py $O > $O/sum.txt 2>&1; st "sum rc $?"
guard > $O/guard1.txt 2>&1 || { st "guard STOP"; exit 3; }; st QX2K_DONE
