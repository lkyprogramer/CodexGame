#!/usr/bin/env bash
# K22-A step 2b, step 1 (k22a2b_s1_contract.json), committed before it runs: FP8 P V in the FP8 global prefill attention
# (ASTRAL_ATTN_PV=f8, kernel astral_ink_attn_prefill_kv8_hi8p) on top of 2a's int8 Q K^T, K22-N3L and K22-N2c (the defaults of
# BASE and CAND). a2_s1.sh's steps with the h arm = CAND with ASTRAL_ATTN_PV=f8: prefill logits (dump-final-logits on the
# k22a_s1 manifests, f16 and kv8) of base, cand and cand_h; pair "default" (base vs cand) byte-identical everywhere, pair "h"
# (cand vs cand_h) on the f16 manifest; selftest and t45_sha of CAND; prefill timing of base, cand and h at K22_LENGTHS (default
# "2048 32768 130944 200704"; KV8 above 65,536) for K22_ROUNDS (default 5) rounds in rotating order. The T44 KL check runs as
# 2a step 1b did, on its 11 windows (8 of 8192, 3 of 130944), into kl1b/: f16, kv8 (ASTRAL_KV8=1: main's kernel, int8 Q K^T
# with f16 P V), kv8h (ASTRAL_KV8=1 ASTRAL_ATTN_PV=f8) and f16t1k (ASTRAL_TMAX=1024, noise), per-position arrays to
# kl1b/pos<L>-<offset>.json. Verdict by a2b_s1_sum.py. Every arm starts without ASTRAL_F16ACC, ASTRAL_ATTN_F16ACC,
# ASTRAL_ATTN_QK, ASTRAL_ATTN_PV, ASTRAL_KV8 and ASTRAL_TMAX.
# usage: a2b_s1.sh BASE CAND
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
BASE=${1:?base executable}; CAND=${2:?candidate executable}
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; PY="$LAB/venv/bin/python"
O="$LAB/runs/k22/a2bs1_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O/kl1b" && echo "$O" > "$LAB/runs/k22/LATEST_A2BS1" || exit 1
echo "$O"
[ -x "$BASE" ] && [ -x "$CAND" ] || { echo "missing executable" >&2; exit 1; }
guard > "$O/guard_before.txt" 2>&1 || exit 3
LENS=${K22_LENGTHS:-2048 32768 130944 200704}; ROUNDS=${K22_ROUNDS:-5}; IDS="$LAB/runs/t17/inputs/ids.json"
W8="38000 76000 114000 152000 190000 228000 266000 302000"; W130="30000 100000 179000"
{ sha256sum "$BASE" "$CAND" "$A1" "$TOOLS/a2b_s1.sh" "$TOOLS/a2b_s1_sum.py" "$TOOLS/a2_s1b_sum.py" "$TOOLS/n3l_s1_sum.py" "$TOOLS/n2_s1_sum.py" "$TOOLS/k22a2b_s1_contract.json" "$LAB/pkg/tools/t25/t25_kld.py" "$IDS"; echo "lengths $LENS rounds $ROUNDS w8 $W8 w130 $W130"; date -u +%FT%TZ; } > "$O/identity.txt"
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
U=(env -u ASTRAL_F16ACC -u ASTRAL_ATTN_F16ACC -u ASTRAL_ATTN_QK -u ASTRAL_ATTN_PV -u ASTRAL_KV8 -u ASTRAL_TMAX)
exe() { case $1 in base) echo "$BASE" ;; *) echo "$CAND" ;; esac; }
aenv() { case $1 in cand_h | h) echo ASTRAL_ATTN_PV=f8 ;; *) echo X=1 ;; esac; }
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
  # informative: largest |logit difference| and top-1 agreement of cand_h (f8 P V) against cand per file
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
# T44 long-context KL on 2a step 1b's windows (a2_s1b.sh's method, every arm with CAND): serving path, batched prefill to
# L - 1024, then decode; the last 1023 positions scored against f16. The single-window check of a2_s1.sh is not run.
K=$O/kl1b; : > "$K/rc.txt"
for L in 8192 130944; do
  W=$W8; [ $L = 130944 ] && W=$W130
  for off in $W; do
    t="$L-$off"
    "$PY" -I - "$IDS" "$off" "$L" "$K/base$t.bin" <<'E'
import json, struct, sys
o, n = int(sys.argv[2]), int(sys.argv[3])
ids = json.load(open(sys.argv[1]))[o:o + n]
if len(ids) != n:
    sys.exit("window past the end of the corpus")
with open(sys.argv[4], "wb") as f:
    f.write(b"_logits_" + struct.pack("<iii", len(ids), 200058, 1) + struct.pack("<%dI" % len(ids), *ids))
E
    echo "$t base rc=$?" >> "$K/rc.txt"
    for m in f16 kv8 kv8h f16t1k; do
      e=(X=1); [ $m = kv8 ] && e=(ASTRAL_KV8=1); [ $m = kv8h ] && e=(ASTRAL_KV8=1 ASTRAL_ATTN_PV=f8); [ $m = f16t1k ] && e=(ASTRAL_TMAX=1024)
      "${U[@]}" "${e[@]}" ASTRAL_DUMP_FIRST=$((L - 1024)) ASTRAL_DUMP_PREFILL=1 timeout 1800 "$CAND" dump-logits "$A1" "$K/base$t.bin" "$K/$m$t.bin" > "$K/kl_$m$t.log" 2>&1
      echo "$t $m rc=$?" >> "$K/rc.txt"
    done
    "$PY" -I "$LAB/pkg/tools/t25/t25_kld.py" "$K/kl$t.json" "bin:$K/f16$t.bin=bin:$K/kv8$t.bin" "bin:$K/f16$t.bin=bin:$K/kv8h$t.bin" "bin:$K/f16$t.bin=bin:$K/f16t1k$t.bin" > "$K/kl$t.txt" 2>&1
    echo "$t kld rc=$?" >> "$K/rc.txt"
    "$PY" -I - "$K/kl$t.json" "$K/pos$t.json" <<'E'
import json, sys
import numpy as np
z = [np.load("%s.%d.npz" % (sys.argv[1], i)) for i in range(3)]
for q in z[1:]:
    if not (np.array_equal(q["pos"], z[0]["pos"]) and np.array_equal(q["ref_arg"], z[0]["ref_arg"])):
        sys.exit("pairs disagree on positions or the reference argmax")
json.dump({"pos": [int(x) for x in z[0]["pos"]], "ref_margin": [round(float(x), 5) for x in z[0]["ref_margin"]],
           "kl": [[float("%.6g" % x) for x in q["kl"]] for q in z], "agree": [[int(bool(x)) for x in q["agree"]] for q in z]},
          open(sys.argv[2], "w"))
E
    echo "$t pos rc=$?" >> "$K/rc.txt"
    ( cd "$K" && sha256sum *"$t".bin >> kl_bins.sha256 ); rm -f "$K"/*"$t".bin
  done
done
klrc=0
echo "kl rc=$klrc" >> "$O/kl.txt"; cat "$K/rc.txt" | grep -vc "rc=0$" | sed "s/^/kl1b steps not ok: /"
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
"$PY" -I "$TOOLS/a2b_s1_sum.py" "$O" > "$O/report.txt" 2>&1; r=$?
cat "$O/report.txt"
echo DONE >> "$O/STATUS"
exit $r
