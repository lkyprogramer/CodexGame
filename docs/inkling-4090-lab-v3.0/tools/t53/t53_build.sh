#!/usr/bin/env bash
# T53 control arm: build a source archive of fork commit 6ae0d2b (no rebuild of the other trees).
# usage: t53_build.sh SRCTAR
set -u
source "$HOME/inkling-lab-v3/env.sh"; guard || exit 3
B="$LAB/scratch/t53_old"; rm -rf "$B"; mkdir -p "$B" "$LAB/runs/t53"; tar xzf "$1" -C "$B"
cd "$B" && ASTRAL_CUDA_ARCHS=89 NVCC="$NVCC" CUDA_PATH="$CUDA_HOME" PATH="$CUDA_HOME/bin:$PATH" nice -n 10 cargo build --release -p astral-cli 2>&1 | tail -3
cp target/release/astral "$LAB/runs/t53/astral-6ae0d2b" && sha256sum "$LAB/runs/t53/astral-6ae0d2b"; guard
