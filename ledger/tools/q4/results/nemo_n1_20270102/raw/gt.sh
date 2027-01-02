#!/usr/bin/env bash
# gt.sh TEST... : builds the model tests from r29/nemo/src and runs GPU tests by hand, with the driver guard around them.
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1; cd "$HOME/inkling-lab-v3" || exit 1
LAB=$PWD; O=$LAB/runs/q4/nemo/ops; A=$LAB/runs/q4/nemo/acts
if [ -z "$NOBUILD" ]; then
  T=$(cd runs/q4/r29/nemo/src && CUDA_VISIBLE_DEVICES="" CARGO_NET_OFFLINE=true CARGO_BUILD_JOBS=12 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" ASTRAL_CUDA_ARCHS=89 CARGO_TARGET_DIR=$LAB/build/ci-gate \
    cargo test --locked --release -p astral-model --lib --no-run 2>&1 | tee $O/gt_build.txt | sed -n 's/.*Executable.*(\(.*\))/\1/p'); [ -n "$T" ] || { grep -E "^error" -A12 $O/gt_build.txt | head -80; exit 1; }
  cp "$T" runs/q4/bin/nemo-gt
fi
[ "$(cat runs/q4/.gpu-maintenance/owner)" = r29 ] || { echo "STOP lease"; exit 1; }
u=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits); [ "$u" -lt 1500 ] || { echo "STOP gpu in use: $u MiB"; exit 1; }
guard > $O/guard_gt.txt 2>&1 || { echo "STOP guard before"; exit 3; }
export ASTRAL_TEST_GPU=1 ASTRAL_TEST_NEMOCHONK=$(ls $LAB/models/nemochonk/*IQ3_XXS.gguf) ASTRAL_TEST_NEMOCHONK_ACTS=$A/short.bin ASTRAL_TEST_NEMOCHONK_LONG=$A/long.bin ASTRAL_TEST_PROMPT=$LAB/runs/q4/nemo/speed CUDA_VISIBLE_DEVICES=0
for t in "$@"; do echo "== $t"; timeout 1500 runs/q4/bin/nemo-gt $t --nocapture --test-threads 1 > $O/gt_$t.txt 2>&1; echo "rc $?"; grep -vE "^(running|failures|)$|^$|^note" $O/gt_$t.txt | tail -${LINES_OUT:-60} | cut -c1-1500; done
guard > $O/guard_gt.txt 2>&1 || { echo "STOP guard after"; exit 3; }
