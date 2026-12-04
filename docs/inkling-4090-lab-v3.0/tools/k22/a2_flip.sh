#!/usr/bin/env bash
# K22-A 2a default switch check (k22a2_s1b_contract.json "default_switch_v3_0_160"), committed before it runs. Prefill logits
# (dump-final-logits on the k22a_s1 manifests, f16 and kv8) of four arms:
#   base   BASE (main 23b9c11), default environment
#   hold   CAND (the step 1 / 1b candidate e2f0f38) with ASTRAL_ATTN_QK=i8, the arm steps 1 and 1b passed
#   flip   FLIP (CAND + the default switch), default environment  -> pair "default" (hold vs flip) must be byte-identical
#   flip0  FLIP with ASTRAL_ATTN_QK=0                             -> pair "optout" (base vs flip0) must be byte-identical
# then selftest and t45_sha of FLIP (default environment); verdict by a2_flip_sum.py. Every arm starts without
# ASTRAL_F16ACC, ASTRAL_ATTN_F16ACC, ASTRAL_ATTN_QK, ASTRAL_KV8 and ASTRAL_TMAX. usage: a2_flip.sh BASE CAND FLIP
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
BASE=${1:?base executable}; CAND=${2:?candidate executable}; FLIP=${3:?default-switch executable}
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; PY="$LAB/venv/bin/python"
O="$LAB/runs/k22/a2flip_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" && echo "$O" > "$LAB/runs/k22/LATEST_A2FLIP" || exit 1
echo "$O"
[ -x "$BASE" ] && [ -x "$CAND" ] && [ -x "$FLIP" ] || { echo "missing executable" >&2; exit 1; }
guard > "$O/guard_before.txt" 2>&1 || exit 3
{ sha256sum "$BASE" "$CAND" "$FLIP" "$A1" "$TOOLS/a2_flip.sh" "$TOOLS/a2_flip_sum.py" "$TOOLS/k22a2_s1b_contract.json"; date -u +%FT%TZ; } > "$O/identity.txt"
"$PY" -I - "$LAB/runs/t17/inputs/ids.json" "$O" <<'E'
import json, sys
ids = json.load(open(sys.argv[1]))
def line(name, lens, n):
    return name + "\t" + ",".join(map(str, lens)) + "\t" + " ".join(map(str, ids[:n]))
open(sys.argv[2] + "/m_f16.tsv", "w").write(line("f16", [2048, 4097, 32768, 65536], 65536) + "\n")
open(sys.argv[2] + "/m_kv8.tsv", "w").write(line("kv8", [65537, 130944, 200704], 200704) + "\n")
E
U=(env -u ASTRAL_F16ACC -u ASTRAL_ATTN_F16ACC -u ASTRAL_ATTN_QK -u ASTRAL_KV8 -u ASTRAL_TMAX)
exe() { case $1 in base) echo "$BASE" ;; hold) echo "$CAND" ;; *) echo "$FLIP" ;; esac; }
aenv() { case $1 in hold) echo ASTRAL_ATTN_QK=i8 ;; flip0) echo ASTRAL_ATTN_QK=0 ;; *) echo X=1 ;; esac; }
for mode in f16 kv8; do
  m=X=1; [ $mode = kv8 ] && m=ASTRAL_KV8=1
  for a in base hold flip flip0; do
    mkdir -p "$O/as_${mode}_$a"
    "${U[@]}" $m $(aenv $a) ASTRAL_DUMP_KINDS=prefill timeout 1200 "$(exe $a)" dump-final-logits "$A1" "$O/m_${mode}.tsv" "$O/as_${mode}_$a" > "$O/as_${mode}_$a.log" 2>&1
    echo "$mode $a rc=$?"
  done
  for p in default:hold:flip optout:base:flip0; do
    IFS=: read -r name x y <<< "$p"; n=0; bad=0
    for f in "$O/as_${mode}_$x"/*.f32; do [ -e "$f" ] || continue; n=$((n + 1)); cmp -s "$f" "$O/as_${mode}_$y/$(basename "$f")" || bad=$((bad + 1)); done
    echo "ident $mode $name: $n files, $bad differ"
  done
done > "$O/ident.txt" 2>&1; cat "$O/ident.txt"
"${U[@]}" timeout 900 "$FLIP" selftest > "$O/selftest.txt" 2>&1; echo "selftest rc=$? $(tail -1 "$O/selftest.txt")" | tee "$O/checks.txt"
echo "f16acc cases $(grep -c '^PASS  gemm_mma4 f16 accumulation ' "$O/selftest.txt")" | tee -a "$O/checks.txt"
grep 'gemm_mma4 f16 accumulation' "$O/selftest.txt" | tee -a "$O/checks.txt"
"${U[@]}" ASTRAL_T45_CANDIDATE="$FLIP" ASTRAL_NUMERIC_RUN_ROOT="$O/numeric" bash "$TOOLS/../t45/t45_sha.sh" > "$O/t45_sha.out" 2>&1; echo "t45 rc=$?" | tee -a "$O/checks.txt"
guard > "$O/guard_after.txt" 2>&1 || exit 3
rm -rf "$O"/as_f16_*/ "$O"/as_kv8_*/
"$PY" -I "$TOOLS/a2_flip_sum.py" "$O" > "$O/report.txt" 2>&1; r=$?
cat "$O/report.txt"
echo DONE >> "$O/STATUS"
exit $r
