#!/usr/bin/env bash
# N1: llama.cpp activations and the comparison, in the gap after Inkling pass 8 (waits for its hold line).
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1; cd "$HOME/inkling-lab-v3" || exit 1
O=$PWD/runs/q4/nemo/acts; mkdir -p $O; st() { echo "$(date -u +%FT%TZ) $*" >> $O/status; }
L=$PWD/ext/nemo/llama; G=$PWD/models/nemochonk/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-IQ3_XXS.gguf
st WAIT
until grep -q "HOLD before 9.E" runs/q4/conc/tl2.status; do sleep 20; done
g++ -O2 -std=c++17 -I$L/include -I$L/ggml/include scratch/nemo/acts.cpp -o $O/acts -Wl,--start-group $(find $L/build-cpu -name '*.a' | grep -E '/lib(llama|ggml[a-z-]*)\.a$') -Wl,--end-group -fopenmp -lpthread -ldl -lm > $O/gxx.txt 2>&1 || { st "STOP g++"; exit 1; }
st SHORT; $O/acts $G runs/q4/nemo/n0b1/t_cpp.txt 8 8 16 $O/short.bin > $O/short.txt 2> $O/short.err || { st "STOP short"; exit 1; }
st LONG; $O/acts $G runs/q4/nemo/n0b1/t_cpp.txt 2568 8 16 $O/long.bin > $O/long.txt 2> $O/long.err || { st "STOP long"; exit 1; }
st TEST
cd runs/q4/r29/nemo/src && CUDA_VISIBLE_DEVICES="" CARGO_NET_OFFLINE=true CARGO_BUILD_JOBS=12 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" ASTRAL_CUDA_ARCHS=89 CARGO_TARGET_DIR=$LAB/build/ci-gate \
  ASTRAL_TEST_NEMOCHONK=$G ASTRAL_TEST_NEMOCHONK_ACTS=$O/short.bin ASTRAL_TEST_NEMOCHONK_LONG=$O/long.bin \
  cargo test --locked --release -p astral-model match_llama_cpp -- --nocapture --test-threads 1 > $O/test.txt 2>&1
st "END test rc $?"; st ACTS_DONE
