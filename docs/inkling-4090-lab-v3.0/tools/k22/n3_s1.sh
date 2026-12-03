#!/usr/bin/env bash
# K22-N3 step 1 (k22n3_contract.json), committed before it runs: P V of the prefill attention accumulated in f16 per tile
# (ASTRAL_ATTN_F16ACC=1). Same steps as n2_s1.sh.
# Prefill logits (dump-final-logits on the k22a_s1 manifests, f16 and kv8) of three arms:
#   base    BASE, default environment
#   cand    CAND, default environment            -> pair "default" (base vs cand) must be byte-identical
#   cand_h  CAND with ASTRAL_ATTN_F16ACC=1            -> pair "h" (cand vs cand_h) is informative (lossy by design)
# then selftest and t45_sha of CAND (default environment), and prefill timing of base (BASE), cand (CAND default) and
# h (CAND, ASTRAL_ATTN_F16ACC=1) at K22_LENGTHS (default "2048 32768 130944"; KV8 above 65,536) for K22_ROUNDS (default 5)
# rounds in rotating order; verdict by n3_s1_sum.py (n2_s1_sum.py with N3's gates). Every arm starts without ASTRAL_F16ACC and ASTRAL_ATTN_F16ACC.
# usage: n3_s1.sh BASE CAND
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
BASE=${1:?base executable}; CAND=${2:?candidate executable}
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; PY="$LAB/venv/bin/python"
O="$LAB/runs/k22/n3_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" && echo "$O" > "$LAB/runs/k22/LATEST_N3" || exit 1
echo "$O"
[ -x "$BASE" ] && [ -x "$CAND" ] || { echo "missing executable" >&2; exit 1; }
guard > "$O/guard_before.txt" 2>&1 || exit 3
LENS=${K22_LENGTHS:-2048 32768 130944}; ROUNDS=${K22_ROUNDS:-5}
{ sha256sum "$BASE" "$CAND" "$A1" "$TOOLS/n3_s1.sh" "$TOOLS/n3_s1_sum.py" "$TOOLS/n2_s1_sum.py" "$TOOLS/k22n3_contract.json"; echo "lengths $LENS rounds $ROUNDS"; date -u +%FT%TZ; } > "$O/identity.txt"
"$PY" -I - "$LAB/runs/t17/inputs/ids.json" "$O" $LENS <<'E'
import json, sys
ids = json.load(open(sys.argv[1]))
def line(name, lens, n):
    return name + "\t" + ",".join(map(str, lens)) + "\t" + " ".join(map(str, ids[:n]))
open(sys.argv[2] + "/m_f16.tsv", "w").write(line("f16", [2048, 4097, 32768, 65536], 65536) + "\n")
open(sys.argv[2] + "/m_kv8.tsv", "w").write(line("kv8", [65537, 130944, 200704], 200704) + "\n")
for L in map(int, sys.argv[3:]):
    open(sys.argv[2] + "/p%d.ids" % L, "w").write(" ".join(map(str, ids[:L])) + "\n")
E
U=(env -u ASTRAL_F16ACC -u ASTRAL_ATTN_F16ACC)
exe() { case $1 in base) echo "$BASE" ;; *) echo "$CAND" ;; esac; }
aenv() { case $1 in cand_h | h) echo ASTRAL_ATTN_F16ACC=1 ;; *) echo X=1 ;; esac; }
for mode in f16 kv8; do
  m=X=1; [ $mode = kv8 ] && m=ASTRAL_KV8=1
  for a in base cand cand_h; do
    mkdir -p "$O/as_${mode}_$a"
    "${U[@]}" $m $(aenv $a) ASTRAL_DUMP_KINDS=prefill timeout 1200 "$(exe $a)" dump-final-logits "$A1" "$O/m_${mode}.tsv" "$O/as_${mode}_$a" > "$O/as_${mode}_$a.log" 2>&1
    echo "$mode $a rc=$?"
  done
  for p in default:base:cand h:cand:cand_h; do
    IFS=: read -r name x y <<< "$p"; n=0; bad=0
    for f in "$O/as_${mode}_$x"/*.f32; do [ -e "$f" ] || continue; n=$((n + 1)); cmp -s "$f" "$O/as_${mode}_$y/$(basename "$f")" || bad=$((bad + 1)); done
    echo "ident $mode $name: $n files, $bad differ"
  done
  # informative: largest |logit difference| and top-1 agreement of cand_h against cand per file
  "$PY" -I - "$O/as_${mode}_cand" "$O/as_${mode}_cand_h" <<'E'
import sys
from array import array
from pathlib import Path
for f in sorted(Path(sys.argv[1]).glob("*.f32")):
    g = Path(sys.argv[2]) / f.name
    if not g.is_file():
        print(f"hdiff {f.name}: missing"); continue
    a, b = array("f"), array("f")
    a.frombytes(f.read_bytes()); b.frombytes(g.read_bytes())
    n = min(len(a), len(b))
    d = max((abs(x - y) for x, y in zip(a[:n], b[:n])), default=0.0)
    print(f"hdiff {f.name}: {n} floats, largest |difference| {d:.4g}, argmax equal {max(range(n), key=a.__getitem__) == max(range(n), key=b.__getitem__) if n else False}")
E
done > "$O/ident.txt" 2>&1; cat "$O/ident.txt"
"${U[@]}" timeout 900 "$CAND" selftest > "$O/selftest.txt" 2>&1; echo "selftest rc=$? $(tail -1 "$O/selftest.txt")" | tee "$O/checks.txt"
echo "f16acc cases $(grep -c '^PASS  gemm_mma4 f16 accumulation ' "$O/selftest.txt")" | tee -a "$O/checks.txt"
grep 'gemm_mma4 f16 accumulation' "$O/selftest.txt" | tee -a "$O/checks.txt"
"${U[@]}" ASTRAL_T45_CANDIDATE="$CAND" ASTRAL_NUMERIC_RUN_ROOT="$O/numeric" bash "$TOOLS/../t45/t45_sha.sh" > "$O/t45_sha.out" 2>&1; echo "t45 rc=$?" | tee -a "$O/checks.txt"
guard || exit 3
run() { local arm=$1 L=$2 i=$3 m=X=1; [ $L -gt 65536 ] && m=ASTRAL_KV8=1
  local log="$O/t_${L}_${arm}_$i.log"
  "${U[@]}" $m $(aenv $arm) timeout 900 "$(exe $arm)" generate "$A1" 2 "@$O/p$L.ids" > "$log" 2>&1
  echo "$i $arm $L rc=$? $(grep -oE 'prompt [0-9]+ tok in [0-9.]+ s' "$log") tok=$(grep '^tokens:' "$log" | sha256sum | cut -c1-16)"
}
arms=(base cand h)
for i in $(seq "$ROUNDS"); do r=$(((i - 1) % 3)); order=("${arms[@]:r}" "${arms[@]:0:r}")
  for L in $LENS; do for a in "${order[@]}"; do run $a $L $i; done; done
done | tee "$O/time.txt"
guard > "$O/guard_after.txt" 2>&1 || exit 3
rm -rf "$O"/as_f16_*/ "$O"/as_kv8_*/
"$PY" -I "$TOOLS/n3_s1_sum.py" "$O" > "$O/report.txt" 2>&1; r=$?
cat "$O/report.txt"
echo DONE >> "$O/STATUS"
exit $r
