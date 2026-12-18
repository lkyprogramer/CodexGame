#!/usr/bin/env bash
# K22-A step 0 (k22a_s0_contract.json), committed before it runs: eager nsys traces of cold prefill at 32,768 and
# 130,944 (KV8, as T53), the per-kernel sum, and the prefill attention split into global / sliding-window layers.
# usage: k22a_s0.sh ASTRAL FORK_COMMIT        (one GPU process at a time; about 15 min)
# K22A_LENGTHS="32768" limits the lengths (v3.0.92: the first run lost 32,768 after nsys; the report and the
# export / stats stderr are now kept when a step fails).
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
AST=${1:?astral executable}; FORK=${2:?fork commit}
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; CFG="$MODELS/inkling-native/config.json"
IDS="$LAB/runs/t53/20261201T034716Z"
O="$LAB/runs/k22/s0_$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$O" && echo "$O" > "$LAB/runs/k22/LATEST_S0" || exit 1
echo "$O"
guard || exit 3
{ sha256sum "$AST" "$TOOLS/k22a_s0.sh" "$TOOLS/k22a_s0.py" "$TOOLS/k22a_s0_contract.json" "$IDS/p32768.ids" "$IDS/p130944.ids" "$CFG"; echo "fork $FORK"; nsys --version; } > "$O/identity.txt" 2>&1
for L in ${K22A_LENGTHS:-32768 130944}; do
  e=(env -u ASTRAL_KV8 -u ASTRAL_WARM_PREFILL -u ASTRAL_CTX -u ASTRAL_NO_PREFILL ASTRAL_NO_GRAPH=1); kv=""
  if (( L >= 130944 )); then e+=(ASTRAL_KV8=1); kv=KV8; fi
  "${e[@]}" timeout 1200 nsys profile --trace=cuda --cuda-graph-trace=node --sample=none --cpuctxsw=none -f true -o "$O/k22a_$L" "$AST" generate "$A1" 1 "@$IDS/p$L.ids" > "$O/k22a_$L.log" 2>&1
  echo "nsys $L rc=$? $(grep -m1 'prompt' "$O/k22a_$L.log")" | tee -a "$O/STATUS"
  # v3.0.101: the kernel-sum CSV is optional; an nsys stats failure (usage error at 32,768 in v3.0.100) no longer
  # skips the analysis, which reads the sqlite export.
  nice -n 10 nsys export --type sqlite -f true -o "$O/k22a_$L.sqlite" "$O/k22a_$L.nsys-rep" > "$O/export_$L.err" 2>&1 &&
  { nice -n 10 nsys stats --force-export=true -r cuda_gpu_kern_sum -f csv -o "$O/k22a_$L" "$O/k22a_$L.sqlite" > "$O/stats_$L.err" 2>&1 || echo "stats $L rc=$? (CSV only)" >> "$O/STATUS"; } &&
  python3 -I "$TOOLS/k22a_s0.py" analyse "$O/k22a_$L.sqlite" "$CFG" "$L" $kv > "$O/summary_$L.json" 2> "$O/analyse_$L.err"
  a=$?; echo "analyse $L rc=$a" | tee -a "$O/STATUS"
  [ "$a" = 0 ] && rm -f "$O/k22a_$L.nsys-rep" "$O/k22a_$L.sqlite"
done
guard || exit 3
python3 -I "$TOOLS/k22a_s0.py" decide "$O" > "$O/report.txt" 2>&1
echo "decide rc=$?" | tee -a "$O/STATUS"
cat "$O/report.txt"
echo DONE >> "$O/STATUS"
