#!/usr/bin/env bash
# K22-N2 step 0 (k22n2_contract.json), committed before it runs: builds n2_mma_bench.cu with the lab's CUDA 12.8 for sm_89,
# records the SASS MMA forms of each kernel, runs the benchmark three times (5 repetitions per kernel each) and judges
# with n2_s0_sum.py. No Astral process, no driver or clock setting; guard before and after (exit 3 = stop and notify).
# usage: n2_s0.sh
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
PY="$LAB/venv/bin/python"; CU="$LAB/toolchains/cuda-12.8/bin"
O="$LAB/runs/k22/n2s0_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" && echo "$O" > "$LAB/runs/k22/LATEST_N2S0" || exit 1
echo "$O"
guard > "$O/guard_before.txt" 2>&1 || exit 3
{ sha256sum "$TOOLS/n2_mma_bench.cu" "$TOOLS/n2_s0.sh" "$TOOLS/n2_s0_sum.py" "$TOOLS/k22n2_contract.json"
  nvidia-smi --query-gpu=name,clocks.sm,clocks.max.sm,temperature.gpu,power.draw --format=csv,noheader; date -u +%FT%TZ; } > "$O/identity.txt" 2>&1
nice -n 19 "$CU/nvcc" -O3 -std=c++17 -gencode arch=compute_89,code=sm_89 -o "$O/n2_mma_bench" "$TOOLS/n2_mma_bench.cu" > "$O/nvcc.txt" 2>&1
echo "nvcc rc=$?" | tee "$O/STATUS"
[ -x "$O/n2_mma_bench" ] || exit 1
"$CU/cuobjdump" -sass "$O/n2_mma_bench" | awk '/Function :/ {f=$3} /HMMA|IMMA/ {split($0, a, /[ ;]+/); for (i in a) if (a[i] ~ /^(HMMA|IMMA)/) n[f " " a[i]]++} END {for (k in n) print k, n[k]}' | sort > "$O/sass.txt"
cat "$O/sass.txt"
for i in 1 2 3; do "$O/n2_mma_bench" 8192 > "$O/run_$i.txt" 2>&1; echo "run $i rc=$?" >> "$O/STATUS"; done
guard > "$O/guard_after.txt" 2>&1 || exit 3
rm -f "$O/n2_mma_bench"
"$PY" -I "$TOOLS/n2_s0_sum.py" "$O" > "$O/report.txt" 2>&1; r=$?
cat "$O/report.txt"
echo DONE >> "$O/STATUS"
exit $r
