#!/usr/bin/env bash
# After N0-a part 2: build, test and time the column layout (rules: cols_rules.md).
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1; cd "$HOME/inkling-lab-v3" || exit 1
R=$PWD; O=$R/runs/q4/nemo/cols; mkdir -p $O; S=$O/status; st() { echo "$(date -u +%FT%TZ) $*" >> $S; }
st WAIT
until tail -1 runs/q4/nemo/n0a2/status | grep -qE "N0A2_DONE|STOP"; do sleep 20; done
tail -1 runs/q4/nemo/n0a2/status | grep -q "STOP.*guard" && { st "STOP driver guard"; exit 3; }
M=$(ls $R/models/nemochonk/*IQ3_XXS.gguf); L=$R/ext/nemo/llama
export CUDA_VISIBLE_DEVICES="" CARGO_NET_OFFLINE=true CARGO_BUILD_JOBS=8 NVCC="$R/toolchains/cuda-12.8/bin/nvcc" ASTRAL_CUDA_ARCHS=89 CARGO_TARGET_DIR=$R/build/ci-gate
st BUILD
(cd runs/q4/r29/nemo/src && cargo test --locked --release -p astral-cpu && cargo build --locked --release -p astral-cpu --example expert_bench) > $O/build.txt 2>&1 || { st "STOP build"; exit 1; }
cp $R/build/ci-gate/release/examples/expert_bench runs/q4/bin/expert_bench3; sha256sum runs/q4/bin/expert_bench3 > $O/binary.sha
g++ -O2 -std=c++17 -I$L/include -I$L/ggml/include scratch/nemo/latents.cpp -o $O/latents -Wl,--start-group $(find $L/build-cpu -name '*.a' | grep -E '/lib(llama|ggml[a-z-]*)\.a$') -Wl,--end-group -fopenmp -lpthread -ldl -lm > $O/gxx.txt 2>&1 || { st "STOP g++"; exit 1; }
st LATENTS
timeout 1800 taskset -c 0-15 $O/latents $M runs/q4/nemo/n0b1/t_cpp.txt 24 16 $O/cpp24.bin > $O/latents.txt 2> $O/latents.err || { st "STOP latents"; exit 1; }
sleep 20
r() { n=$1; shift; st "RUN $n"; (cd /tmp && timeout 1800 $R/runs/q4/bin/expert_bench3 $M --replay $O/cpp24.bin --tokens 72 --max-threads 16 "$@") > $O/$n.jsonl 2> $O/$n.err; st "END $n rc $?"; }
r T1 --tiles; r C1 --columns; r M1 --file-columns; r M2 --file-columns; r C2 --columns; r T2 --tiles
st COLS_DONE
