#!/bin/bash
# v3.0.481 G1: llama.cpp at b4db4eb for the 4090 (user-space CUDA 12.8 toolchain)
T=~/inkling-lab-v3/toolchains/cuda-12.8; S=~/glimmer/llama.cpp; B=$S/build
export CUDA_HOME=$T PATH=$T/bin:$PATH
cmake -S $S -B $B -G Ninja -DCMAKE_BUILD_TYPE=Release -DGGML_CUDA=ON -DCMAKE_CUDA_COMPILER=$T/bin/nvcc -DCUDAToolkit_ROOT=$T -DCMAKE_CUDA_ARCHITECTURES=89 -DGGML_NATIVE=ON \
  -DBUILD_SHARED_LIBS=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_BUILD_UI=OFF -DLLAMA_OPENSSL=OFF -DLLAMA_BUILD_COMMIT=b4db4eb -DLLAMA_BUILD_NUMBER=1 -DCMAKE_BUILD_RPATH=$T/lib || { echo BUILD_FAIL; exit 1; }
nice cmake --build $B -j 24 --target llama-server llama-bench llama-tokenize && $B/bin/llama-server --version && sha256sum $B/bin/llama-server && echo BUILD_DONE || echo BUILD_FAIL
