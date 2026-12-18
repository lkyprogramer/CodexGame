#!/usr/bin/env bash
# K22-N2c merge check (k22n2c_contract.json merge_v3_0_142), committed before it runs. Prefill logits (dump-final-logits on
# the k22a_s1 manifests, f16 and kv8) of five arms:
#   base   BASE (main with K22-N3L, 1c8787f), default environment
#   orig   ORIG (K22-N2c as built for its G2 and num-4L, 6a0735f) with ASTRAL_F16ACC=fp4h32
#   hold   CANDR (the N2c commits rebased onto 1c8787f, 3efd423) with ASTRAL_F16ACC=fp4h32
#   flip   FLIP (CANDR + the default switch, 23b9c11), default environment
#   flip0  FLIP with ASTRAL_F16ACC=0
# pairs (byte-identical): carry (orig vs hold, f16 only: ORIG lacks K22-N3L, which changes kv8 files), default (hold vs flip)
# and optout (base vs flip0); selftest and t45_sha of FLIP; the long-context GEMM check (t44_kl128.sh's method, f16 K/V) at
# KL_LENGTHS (default "8192 130944") with FLIP: f32acc (ASTRAL_F16ACC=0, the reference), dflt (default), noise
# (ASTRAL_F16ACC=0 ASTRAL_TMAX=1024), t25_kld.py pairs f32acc = dflt, f32acc = noise; prefill timing (informative) of base
# and flip at K22_LENGTHS (default "2048 32768 130944 200704"; KV8 above 65,536) for K22_ROUNDS (default 3) rounds.
# Verdict by n2cm_sum.py. Every arm starts without ASTRAL_F16ACC, ASTRAL_ATTN_F16ACC, ASTRAL_KV8 and ASTRAL_TMAX.
# usage: n2cm_check.sh BASE ORIG CANDR FLIP
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
BASE=${1:?base}; ORIG=${2:?orig}; CANDR=${3:?rebased candidate}; FLIP=${4:?default switch}
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; PY="$LAB/venv/bin/python"
O="$LAB/runs/k22/n2cm_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" && echo "$O" > "$LAB/runs/k22/LATEST_N2CM" || exit 1
echo "$O"
for x in "$BASE" "$ORIG" "$CANDR" "$FLIP"; do [ -x "$x" ] || { echo "missing $x" >&2; exit 1; }; done
guard > "$O/guard_before.txt" 2>&1 || exit 3
LENS=${K22_LENGTHS:-2048 32768 130944 200704}; KLL=${KL_LENGTHS:-8192 130944}; ROUNDS=${K22_ROUNDS:-3}
{ sha256sum "$BASE" "$ORIG" "$CANDR" "$FLIP" "$A1" "$TOOLS/n2cm_check.sh" "$TOOLS/n2cm_sum.py" "$TOOLS/k22n2c_contract.json" "$LAB/pkg/tools/t25/t25_kld.py"; echo "lengths $LENS rounds $ROUNDS kl $KLL"; date -u +%FT%TZ; } > "$O/identity.txt"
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
exe() { case $1 in base) echo "$BASE" ;; orig) echo "$ORIG" ;; hold) echo "$CANDR" ;; *) echo "$FLIP" ;; esac; }
aenv() { case $1 in orig | hold) echo ASTRAL_F16ACC=fp4h32 ;; flip0) echo ASTRAL_F16ACC=0 ;; *) echo X=1 ;; esac; }
for mode in f16 kv8; do
  m=X=1; [ $mode = kv8 ] && m=ASTRAL_KV8=1
  arms="base hold flip flip0"; [ $mode = f16 ] && arms="base orig hold flip flip0"
  for a in $arms; do
    mkdir -p "$O/as_${mode}_$a"
    "${U[@]}" $m $(aenv $a) ASTRAL_DUMP_KINDS=prefill timeout 1200 "$(exe $a)" dump-final-logits "$A1" "$O/m_${mode}.tsv" "$O/as_${mode}_$a" > "$O/as_${mode}_$a.log" 2>&1
    echo "$mode $a rc=$?"
  done
  pairs="default:hold:flip optout:base:flip0"; [ $mode = f16 ] && pairs="carry:orig:hold $pairs"
  for p in $pairs; do
    IFS=: read -r name x y <<< "$p"; n=0; bad=0
    for f in "$O/as_${mode}_$x"/*.f32; do [ -e "$f" ] || continue; n=$((n + 1)); cmp -s "$f" "$O/as_${mode}_$y/$(basename "$f")" || bad=$((bad + 1)); done
    echo "ident $mode $name: $n files, $bad differ"
  done
done > "$O/ident.txt" 2>&1; cat "$O/ident.txt"
"${U[@]}" timeout 900 "$FLIP" selftest > "$O/selftest.txt" 2>&1; echo "selftest rc=$? $(tail -1 "$O/selftest.txt")" | tee "$O/checks.txt"
echo "f16acc cases $(grep -c '^PASS  gemm_mma4 f16 accumulation ' "$O/selftest.txt")" | tee -a "$O/checks.txt"
"${U[@]}" ASTRAL_T45_CANDIDATE="$FLIP" ASTRAL_NUMERIC_RUN_ROOT="$O/numeric" bash "$TOOLS/../t45/t45_sha.sh" > "$O/t45_sha.out" 2>&1; echo "t45 rc=$?" | tee -a "$O/checks.txt"
rm -rf "$O"/as_f16_*/ "$O"/as_kv8_*/
guard || exit 3
klrc=0
for L in $KLL; do
  "$PY" -I - "$LAB/runs/t17/inputs/ids.json" "$L" "$O/base$L.bin" <<'E' || klrc=1
import json, struct, sys
ids = json.load(open(sys.argv[1]))[:int(sys.argv[2])]
with open(sys.argv[3], "wb") as f:
    f.write(b"_logits_" + struct.pack("<iii", len(ids), 200058, 1) + struct.pack("<%dI" % len(ids), *ids))
E
  for m in f32acc dflt noise; do
    e=(X=1); [ $m = f32acc ] && e=(ASTRAL_F16ACC=0); [ $m = noise ] && e=(ASTRAL_F16ACC=0 ASTRAL_TMAX=1024)
    "${U[@]}" "${e[@]}" ASTRAL_DUMP_FIRST=$((L - 1024)) ASTRAL_DUMP_PREFILL=1 timeout 1800 "$FLIP" dump-logits "$A1" "$O/base$L.bin" "$O/$m$L.bin" > "$O/kl_$m$L.log" 2>&1 || klrc=1
  done
  "$PY" -I "$LAB/pkg/tools/t25/t25_kld.py" "$O/kl$L.json" "bin:$O/f32acc$L.bin=bin:$O/dflt$L.bin" "bin:$O/f32acc$L.bin=bin:$O/noise$L.bin" > "$O/kl$L.txt" 2>&1 || klrc=1
  { echo "== L $L (pair 0: f32acc = dflt, pair 1: f32acc = noise)"; cat "$O/kl$L.txt"; } >> "$O/kl.txt"
  ( cd "$O" && sha256sum *"$L".bin >> kl_bins.sha256 ); rm -f "$O"/*"$L".bin
done
echo "kl rc=$klrc" >> "$O/kl.txt"; cat "$O/kl.txt"
guard || exit 3
run() { local arm=$1 L=$2 i=$3 m=X=1; [ $L -gt 65536 ] && m=ASTRAL_KV8=1
  local log="$O/t_${L}_${arm}_$i.log"
  "${U[@]}" $m timeout 900 "$(exe $arm)" generate "$A1" 2 "@$O/p$L.ids" > "$log" 2>&1
  echo "$i $arm $L rc=$? $(grep -oE 'prompt [0-9]+ tok in [0-9.]+ s' "$log") tok=$(grep '^tokens:' "$log" | sha256sum | cut -c1-16)"
}
arms=(base flip)
for i in $(seq "$ROUNDS"); do r=$(((i - 1) % 2)); order=("${arms[@]:r}" "${arms[@]:0:r}")
  for L in $LENS; do for a in "${order[@]}"; do run $a $L $i; done; done
done | tee "$O/time.txt"
guard > "$O/guard_after.txt" 2>&1 || exit 3
"$PY" -I "$TOOLS/n2cm_sum.py" "$O" > "$O/report.txt" 2>&1; r=$?
cat "$O/report.txt"
echo DONE >> "$O/STATUS"
exit $r
