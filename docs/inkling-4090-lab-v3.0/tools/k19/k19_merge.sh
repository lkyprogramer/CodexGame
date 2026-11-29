#!/usr/bin/env bash
# After merging K19 + DM-02 into the fork: rebuild the default binary, t45_sha.sh, the t45-diff
# negative control (ASTRAL_DECODE_LEGACY=1 makes decode differ from a verify row, so t45-diff must
# exit non-zero; default must exit 0), then T14's two Astral configurations. usage: k19_merge.sh
set -u
source "$HOME/inkling-lab-v3/env.sh"
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; AST="$LAB/src/astral/target/release/astral"; PY="$LAB/venv/bin/python"
O="$LAB/runs/k19/$(date -u +%Y%m%dT%H%M%SZ)-merge"; mkdir -p "$O"; rc=0
guard || exit 3
( cd "$LAB/src/astral" && export ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" && set -o pipefail && nice -n 10 cargo build --release 2>&1 | grep -E "^error|Finished" ) || exit 1
guard || exit 3
sha256sum "$AST"
bash "$LAB/pkg/tools/t45/t45_sha.sh" > "$O/sha.out" 2>&1 || rc=1; tail -5 "$O/sha.out"
"$PY" -I -c "import json,sys; print(' '.join(map(str, json.load(open(sys.argv[1]))[:2008])))" "$LAB/runs/t17/inputs/ids.json" > "$O/p.ids"
"$AST" t45-diff "$A1" 2000 7 "@$O/p.ids" > "$O/d.txt" 2>&1; a=$?
ASTRAL_DECODE_LEGACY=1 "$AST" t45-diff "$A1" 2000 7 "@$O/p.ids" > "$O/n.txt" 2>&1; b=$?
echo "t45-diff default rc=$a ($(tail -1 "$O/d.txt")), legacy control rc=$b ($(tail -1 "$O/n.txt"))"
[ $a = 0 ] && [ $b != 0 ] || rc=1
CONFIGS="astral-ar astral-dspark" bash "$LAB/pkg/tools/t14/t14.sh" > "$O/t14.out" 2>&1 || rc=1
"$PY" -I "$LAB/runs/t14_report.py" "$(cat "$LAB/runs/t14/LATEST")" | grep -E '"astral|decode_tps_mean|ttft'
guard || exit 3
echo "rc=$rc"; echo MERGE_DONE; exit $rc
