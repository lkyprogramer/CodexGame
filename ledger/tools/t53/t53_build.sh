#!/usr/bin/env bash
# T53 control arm: build a source archive of fork commit 6ae0d2b (no rebuild of the other trees).
# usage: t53_build.sh SRCTAR
set -euo pipefail
source "$HOME/inkling-lab-v3/env.sh"
guard || exit 3
mkdir -p "$LAB/scratch" "$LAB/runs/t53"
B=$(mktemp -d "$LAB/scratch/t53_old.XXXXXX")
echo "T53 control build evidence: $B"
tar -xzf "$1" -C "$B" > "$B/extract.log" 2>&1
(
  cd "$B"
  export ASTRAL_CUDA_ARCHS=89 NVCC="$NVCC" CUDA_PATH="$CUDA_HOME" PATH="$CUDA_HOME/bin:$PATH"
  nice -n 10 cargo build --release -p astral-cli --target-dir "$B/target"
) > "$B/build.log" 2>&1
guard || exit 3
TARGET="$LAB/runs/t53/astral-6ae0d2b"
PENDING=$(mktemp "$LAB/runs/t53/.astral-6ae0d2b.XXXXXX")
trap 'rm -f "$PENDING"' EXIT
install -m 755 "$B/target/release/astral" "$PENDING"
mv "$PENDING" "$TARGET"
sha256sum "$TARGET" | tee "$B/binary.sha256"
