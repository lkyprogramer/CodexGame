#!/usr/bin/env bash
# Puts the old logic back, one place at a time, and shows which new tests fail; restores the checkout after each.
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB/src/q4m0" || exit 1
[ -z "$(git status --porcelain --untracked-files=no)" ] || { echo "checkout not clean"; exit 1; }
export CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
trap 'git checkout -q -- crates' EXIT
run() { # name file sed-expression
  sed -i "$3" "$2"
  echo "== $1 (changed lines: $(git diff --numstat -- "$2" | cut -f1))"
  nice -n 19 timeout 500 cargo test --release -j 2 -p astral-api --lib > /tmp/p0_mut.log 2>&1
  grep -E '^test .*FAILED|^test result|^error' /tmp/p0_mut.log
  git checkout -q -- crates
}
run queue crates/api/src/engine.rs 's/p\.jobs\.len() >= self\.capacity/p.jobs.len() == self.capacity/'
run halt_engine crates/api/src/qwen4engine.rs 's/ || job\.halt\.load(Ordering::Relaxed) {/ {/'
run halt_http crates/api/src/lib.rs 's/^ *halt\.store(true, Ordering::Relaxed);$//'
run parser crates/api/src/qwen4chat.rs 's/^        if tok == c\.tool_open {$/        if false {/'
rm -f /tmp/p0_mut.log
git status --porcelain --untracked-files=no | wc -l
