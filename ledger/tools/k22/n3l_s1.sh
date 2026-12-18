#!/usr/bin/env bash
# K22-N3L step 1 (k22n3l_contract.json), committed before it runs: P V of the prefill attention accumulated in f16 per tile on
# the FP8 global K/V only (ASTRAL_ATTN_F16ACC=kv8). Same steps as n2_s1.sh (arms below, h = CAND with ASTRAL_ATTN_F16ACC=kv8),
# plus the T44 long-context KL check (t44_kl128.sh's method) at KL_LENGTHS (default "8192 130944"), all with CAND: f16 (default),
# kv8 (ASTRAL_KV8=1), kv8h (ASTRAL_KV8=1 ASTRAL_ATTN_F16ACC=kv8) and f16t1k (ASTRAL_TMAX=1024, the noise reference); t25_kld.py
# pairs f16 = kv8, f16 = kv8h, f16 = f16t1k.
# Prefill logits (dump-final-logits on the k22a_s1 manifests, f16 and kv8) of three arms:
#   base    BASE, default environment
#   cand    CAND, default environment            -> pair "default" (base vs cand) must be byte-identical
#   cand_h  CAND with ASTRAL_ATTN_F16ACC=kv8            -> pair "h" (cand vs cand_h) is informative (lossy by design)
# then selftest and t45_sha of CAND (default environment), and prefill timing of base (BASE), cand (CAND default) and
# h (CAND, ASTRAL_ATTN_F16ACC=kv8) at K22_LENGTHS (default "2048 32768 130944 200704"; KV8 above 65,536) for K22_ROUNDS (default 5)
# rounds in rotating order; verdict by n3l_s1_sum.py. Every arm starts without ASTRAL_F16ACC, ASTRAL_ATTN_F16ACC, ASTRAL_KV8 and ASTRAL_TMAX.
# usage: n3l_s1.sh BASE CAND
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
BASE=${1:?base executable}; CAND=${2:?candidate executable}
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; PY="$LAB/venv/bin/python"
O="$LAB/runs/k22/n3l_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" && echo "$O" > "$LAB/runs/k22/LATEST_N3L" || exit 1
echo "$O"
[ -x "$BASE" ] && [ -x "$CAND" ] || { echo "missing executable" >&2; exit 1; }
guard > "$O/guard_before.txt" 2>&1 || exit 3
LENS=${K22_LENGTHS:-2048 32768 130944 200704}; KLL=${KL_LENGTHS:-8192 130944}; ROUNDS=${K22_ROUNDS:-5}
{ sha256sum "$BASE" "$CAND" "$A1" "$TOOLS/n3l_s1.sh" "$TOOLS/n3l_s1_sum.py" "$TOOLS/n2_s1_sum.py" "$TOOLS/k22n3l_contract.json" "$LAB/pkg/tools/t25/t25_kld.py" "$LAB/runs/t17/inputs/ids.json"; echo "lengths $LENS rounds $ROUNDS kl $KLL"; date -u +%FT%TZ; } > "$O/identity.txt"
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
U=(env -u ASTRAL_F16ACC -u ASTRAL_ATTN_F16ACC -u ASTRAL_KV8 -u ASTRAL_TMAX)
exe() { case $1 in base) echo "$BASE" ;; *) echo "$CAND" ;; esac; }
aenv() { case $1 in cand_h | h) echo ASTRAL_ATTN_F16ACC=kv8 ;; *) echo X=1 ;; esac; }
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
# T44 long-context KL (t44_kl128.sh's method, every arm with CAND): serving path, batched prefill to L - 1024, then decode;
# the last 1023 positions scored against f16.
klrc=0
for L in $KLL; do
  "$PY" -I - "$LAB/runs/t17/inputs/ids.json" "$L" "$O/base$L.bin" <<'E' || klrc=1
import json, struct, sys
ids = json.load(open(sys.argv[1]))[:int(sys.argv[2])]
with open(sys.argv[3], "wb") as f:
    f.write(b"_logits_" + struct.pack("<iii", len(ids), 200058, 1) + struct.pack("<%dI" % len(ids), *ids))
E
  for m in f16 kv8 kv8h f16t1k; do
    e=(X=1); [ $m = kv8 ] && e=(ASTRAL_KV8=1); [ $m = kv8h ] && e=(ASTRAL_KV8=1 ASTRAL_ATTN_F16ACC=kv8); [ $m = f16t1k ] && e=(ASTRAL_TMAX=1024)
    "${U[@]}" "${e[@]}" ASTRAL_DUMP_FIRST=$((L - 1024)) ASTRAL_DUMP_PREFILL=1 timeout 1800 "$CAND" dump-logits "$A1" "$O/base$L.bin" "$O/$m$L.bin" > "$O/kl_$m$L.log" 2>&1 || klrc=1
  done
  "$PY" -I "$LAB/pkg/tools/t25/t25_kld.py" "$O/kl$L.json" "bin:$O/f16$L.bin=bin:$O/kv8$L.bin" "bin:$O/f16$L.bin=bin:$O/kv8h$L.bin" "bin:$O/f16$L.bin=bin:$O/f16t1k$L.bin" > "$O/kl$L.txt" 2>&1 || klrc=1
  { echo "== L $L (pair 0: f16 = kv8, pair 1: f16 = kv8h, pair 2: f16 = f16t1k)"; cat "$O/kl$L.txt"; } >> "$O/kl.txt"
  ( cd "$O" && sha256sum *"$L".bin >> kl_bins.sha256 ); rm -f "$O"/*"$L".bin
done
echo "kl rc=$klrc" >> "$O/kl.txt"; cat "$O/kl.txt"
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
"$PY" -I "$TOOLS/n3l_s1_sum.py" "$O" > "$O/report.txt" 2>&1; r=$?
cat "$O/report.txt"
echo DONE >> "$O/STATUS"
exit $r
