source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
export CARGO_TARGET_DIR="$Q/target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" CARGO_NET_OFFLINE=true
unset CARGO_BUILD_JOBS
cd "$Q/src"
