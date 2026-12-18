#!/usr/bin/env bash
# K18 step 1: more keys in flight for the KV8 split attention. Builds k18_step1.patch (step 0's
# variants plus GK = 16) in the separate tree and measures (a) nsys plain decode after 130944 /
# 204800 tokens with GK 8 and 16, (b) spec-generate DFlash2 k = 7, 256 tokens, after 204800 tokens
# with the current kernel, GK 8 and GK 16 (verify passes use the same kernel; each run also checks
# spec == plain greedy). Timing only; the kernel picked goes into the fork separately.
set -u
source "$HOME/inkling-lab-v3/env.sh"
S="$LAB/src/astral-k18"; A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"
O="$LAB/runs/k18/$(date -u +%Y%m%dT%H%M%SZ)-step1"; mkdir -p "$O"; echo "$O" > "$LAB/runs/k18/LATEST_STEP1"
IDS="$LAB/runs/t44/20261128T173835Z-cap/p204800.ids"
guard || exit 3
rm -rf "$S/crates"; mkdir -p "$S"
tar -C "$LAB/src/astral" --exclude='./target*' --exclude=./.git -cf - . | tar -C "$S" -xf -
( cd "$S" && patch -p1 < "$LAB/pkg/tools/k18/k18_step1.patch" ) || exit 1
cd "$S" || exit 1
export CARGO_TARGET_DIR="$S/target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
nice cargo build --release 2>&1 | grep -E "^error|Finished" | head -20
AST="$S/target/release/astral"; [ -x "$AST" ] || exit 1
sha256sum "$AST" > "$O/identity.txt"
guard || exit 3
bash "$LAB/pkg/tools/t44/t44_prof.sh" "$AST" "130944:kv8:ASTRAL_K18=gk8 130944:kv8:ASTRAL_K18=gk16 204800:kv8:ASTRAL_K18=gk8 204800:kv8:ASTRAL_K18=gk16" | grep -E "^==|astral_ink_attn_split|decode steps" | tee "$O/prof.txt"
for v in base gk8 gk16; do
  env ASTRAL_K18=$v "$AST" spec-generate "$A1" "$MODELS/dflash2" 7 256 "@$IDS" > "$O/spec_$v.log" 2>&1
  echo "spec df2 204800 $v rc=$? $(grep -E "^run 1" "$O/spec_$v.log" | grep -o "= [0-9.]* tok/s.*") | $(grep -o "plain decode [0-9]* tok at [0-9.]* tok/s" "$O/spec_$v.log") | $(grep -o "equals plain greedy for the first [0-9]* / [0-9]*" "$O/spec_$v.log") | $(grep -o "at [0-9]* / [0-9]* positions" "$O/spec_$v.log")" | tee -a "$O/summary.txt"
done
guard || exit 3
