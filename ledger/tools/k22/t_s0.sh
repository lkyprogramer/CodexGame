#!/usr/bin/env bash
# K22-T step 0 (tools/k22/k22t_s0_contract.json): prefill chunks of 4,096 tokens (ASTRAL_TMAX=4096) against the default
# 2,048 on the same binary: 3 alternating timing rounds at 32,768 / 130,944 / 200,704 with the peak device memory of each
# run (nvidia-smi every 200 ms), and the final prefill logits of both chunk sizes at 32,768 (f16) and 130,944 (KV8).
# usage: t_s0.sh ASTRAL
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
BIN=${1:?executable}
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; PY="$LAB/venv/bin/python"
O="$LAB/runs/k22/ts0_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" && echo "$O" > "$LAB/runs/k22/LATEST_TS0" || exit 1
echo "$O"
guard > "$O/guard_before.txt" 2>&1 || exit 3
{ sha256sum "$BIN" "$TOOLS/t_s0.sh" "$TOOLS/t_s0_sum.py" "$TOOLS/k22t_s0_contract.json"; date -u +%FT%TZ; } > "$O/identity.txt"
unset ASTRAL_TMAX ASTRAL_KV8
"$PY" -I - "$LAB/runs/t17/inputs/ids.json" "$O" <<'E'
import json, sys
ids = json.load(open(sys.argv[1]))
for L in (32768, 130944, 200704):
    open(sys.argv[2] + "/p%d.ids" % L, "w").write(" ".join(map(str, ids[:L])) + "\n")
open(sys.argv[2] + "/m_f16.tsv", "w").write("f16\t32768\t" + " ".join(map(str, ids[:32768])) + "\n")
open(sys.argv[2] + "/m_kv8.tsv", "w").write("kv8\t130944\t" + " ".join(map(str, ids[:130944])) + "\n")
E
run() { local arm=$1 L=$2 i=$3 e=(X=1)
  [ $arm = t4096 ] && e+=(ASTRAL_TMAX=4096)
  [ $L -gt 65536 ] && e+=(ASTRAL_KV8=1)
  local log="$O/t_${L}_${arm}_$i.log" vr="$O/vram_${L}_${arm}_$i.txt"
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 200 > "$vr" 2>/dev/null & local sm=$!
  env "${e[@]}" timeout 900 "$BIN" generate "$A1" 2 "@$O/p$L.ids" > "$log" 2>&1; local rc=$?
  kill $sm 2>/dev/null; wait $sm 2>/dev/null
  echo "$i $arm $L rc=$rc $(grep -oE 'prompt [0-9]+ tok in [0-9.]+ s' "$log") tok=$(grep '^tokens:' "$log" | sha256sum | cut -c1-16) peak_mib=$(sort -n "$vr" | tail -1)"
}
for i in 1 2 3; do order=(t2048 t4096); [ $i = 2 ] && order=(t4096 t2048)
  for L in 32768 130944 200704; do for a in "${order[@]}"; do run $a $L $i; done; done
done | tee "$O/time.txt"
guard || exit 3
{
  for a in t2048 t4096; do
    e=(ASTRAL_DUMP_KINDS=prefill); [ $a = t4096 ] && e+=(ASTRAL_TMAX=4096)
    mkdir -p "$O/lf_$a" "$O/lk_$a"
    env "${e[@]}" timeout 900 "$BIN" dump-final-logits "$A1" "$O/m_f16.tsv" "$O/lf_$a" > "$O/lf_$a.log" 2>&1; echo "dump f16 $a rc=$?"
    env "${e[@]}" ASTRAL_KV8=1 timeout 1200 "$BIN" dump-final-logits "$A1" "$O/m_kv8.tsv" "$O/lk_$a" > "$O/lk_$a.log" 2>&1; echo "dump kv8 $a rc=$?"
  done
  "$PY" -I - "$O" <<'E'
import glob, math, os, sys
from array import array
o = sys.argv[1]
for kind in ("lf", "lk"):
    for f in sorted(glob.glob(f"{o}/{kind}_t2048/*.f32")):
        g = f"{o}/{kind}_t4096/" + os.path.basename(f)
        a, b = array("f"), array("f")
        a.frombytes(open(f, "rb").read()); b.frombytes(open(g, "rb").read())
        same = a.tobytes() == b.tobytes()
        ma, mb = max(a), max(b)
        za = sum(math.exp(x - ma) for x in a); zb = sum(math.exp(x - mb) for x in b)
        kl = sum(math.exp(x - ma) / za * ((x - ma - math.log(za)) - (y - mb - math.log(zb))) for x, y in zip(a, b))
        top = max(range(len(a)), key=a.__getitem__) == max(range(len(b)), key=b.__getitem__)
        print(f"logits {kind} {os.path.basename(f)}: n {len(a)} identical {same} max_abs {max(abs(x - y) for x, y in zip(a, b)):.4g} kl {kl:.4g} top1_same {top}")
E
} > "$O/logits.txt" 2>&1; cat "$O/logits.txt"
rm -rf "$O"/lf_t2048 "$O"/lf_t4096 "$O"/lk_t2048 "$O"/lk_t4096
"$PY" -I "$TOOLS/t_s0_sum.py" "$O" > "$O/report.txt" 2>&1; c=$?; cat "$O/report.txt"
guard > "$O/guard_after.txt" 2>&1 || exit 3
echo "DONE rc=$c" >> "$O/STATUS"
exit $c
