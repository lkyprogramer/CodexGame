#!/usr/bin/env bash
# K22-N2b (k22n2b_contract.json), committed before it runs: which GEMM family's f16 accumulation (K22-N2) moves T20
# set B prefill. CAND (fork k22n2b-split) reads ASTRAL_F16ACC = 1 (both families, as K22-N2), fp4 (NVFP4 mma4 and
# mma4_situ only) or q8 (Q8_0 mma4 only). For each arm off / 1 / fp4 / q8 it dumps set-B step and prefill logits
# (dump-final-logits on REF's manifest_b.tsv) and judges num-3 b_prefill against REF's llama.cpp single / batch logits
# as t20_judge.sh does. Controls: arm off must equal MAIN's set-B step and prefill files byte for byte (main 7bdc123's
# passing G2), arm 1 must equal REF's (K22-N2's failed G2) and every arm's step files must equal arm off's. Then
# prefill timing of off / fp4 / q8 / 1 at K22_LENGTHS (default "32768 130944"; KV8 above 65,536) for K22_ROUNDS
# (default 3) rounds in rotating order. Verdict by n2b_sum.py.
# usage: n2b_t20.sh CAND REF_T20_DIR MAIN_T20_DIR
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
CAND=${1:?candidate executable}; REF=${2:?reference T20 dir}; MAIN=${3:?main T20 dir}
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; PY="$LAB/venv/bin/python"
LC="$LAB/src/astral/bench/llamacpp_compare/logit_compare.py"; R3="$LAB/pkg/tools/t19/rule_num3.json"
O="$LAB/runs/k22/n2b_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" && echo "$O" > "$LAB/runs/k22/LATEST_N2B" || exit 1
echo "$O"
[ -x "$CAND" ] && [ -f "$REF/manifest_b.tsv" ] && [ -d "$REF/ll" ] && [ -d "$REF/as" ] && [ -d "$MAIN/as" ] || { echo "missing input" >&2; exit 1; }
guard > "$O/guard_before.txt" 2>&1 || exit 3
LENS=${K22_LENGTHS:-32768 130944}; ROUNDS=${K22_ROUNDS:-3}; ARMS=(off 1 fp4 q8)
{ sha256sum "$CAND" "$A1" "$REF/manifest_b.tsv" "$R3" "$LC" "$TOOLS/n2b_t20.sh" "$TOOLS/n2b_sum.py" "$TOOLS/k22n2b_contract.json"; echo "ref $REF main $MAIN lengths $LENS rounds $ROUNDS"; date -u +%FT%TZ; } > "$O/identity.txt"
U=(env -u ASTRAL_F16ACC -u ASTRAL_ATTN_F16ACC)
aenv() { case $1 in off) echo X=1 ;; *) echo "ASTRAL_F16ACC=$1" ;; esac; }
cd "$O" || exit 1
"$PY" -I "$LC" compare "$REF/manifest_b.tsv" "$REF/ll:single" "$REF/ll:batch" ref_b_prefill.jsonl > ref_b_prefill.json 2> ref.err; echo "ref rc=$?" > num.txt
for a in "${ARMS[@]}"; do
  mkdir -p "$O/$a/as" && cp "$REF/manifest_b.tsv" "$O/$a/" || exit 1
  ( cd "$O/$a" && "${U[@]}" $(aenv $a) ASTRAL_DUMP_KINDS=step,prefill timeout 1200 "$CAND" dump-final-logits "$A1" manifest_b.tsv as > dump.log 2>&1 ); echo "dump $a rc=$?" >> num.txt
  ( cd "$O/$a" && "$PY" -I "$LC" compare manifest_b.tsv as:step as:prefill cand_b_prefill.jsonl > cand_b_prefill.json \
      && "$PY" -I "$LC" judge-paired manifest_b.tsv cand_b_prefill.jsonl "$O/ref_b_prefill.jsonl" "$R3" > num3_b_prefill.json ); echo "num-3 $a rc=$?" >> num.txt
done
idn() {  # <label> <dir a> <dir b> <glob>: files of a (glob) against the same names in b
  local n=0 bad=0 f; for f in $2/$4; do [ -e "$f" ] || continue; n=$((n + 1)); cmp -s "$f" "$3/$(basename "$f")" || bad=$((bad + 1)); done
  echo "ident $1: $n files, $bad differ" >> num.txt
}
idn "off main" "$O/off/as" "$MAIN/as" "b*.f32"
idn "1 ref" "$O/1/as" "$REF/as" "b*.f32"
for a in 1 fp4 q8; do idn "$a step" "$O/$a/as" "$O/off/as" "b*.step.f32"; done
cat num.txt
guard || exit 3
"$PY" -I - "$LAB/runs/t17/inputs/ids.json" "$O" $LENS <<'E'
import json, sys
ids = json.load(open(sys.argv[1]))
for L in map(int, sys.argv[3:]):
    open(sys.argv[2] + "/p%d.ids" % L, "w").write(" ".join(map(str, ids[:L])) + "\n")
E
run() { local arm=$1 L=$2 i=$3 m=X=1; [ $L -gt 65536 ] && m=ASTRAL_KV8=1
  local log="$O/t_${L}_${arm}_$i.log"
  "${U[@]}" $m $(aenv $arm) timeout 900 "$CAND" generate "$A1" 2 "@$O/p$L.ids" > "$log" 2>&1
  echo "$i $arm $L rc=$? $(grep -oE 'prompt [0-9]+ tok in [0-9.]+ s' "$log") tok=$(grep '^tokens:' "$log" | sha256sum | cut -c1-16)"
}
for i in $(seq "$ROUNDS"); do r=$(((i - 1) % 4)); order=("${ARMS[@]:r}" "${ARMS[@]:0:r}")
  for L in $LENS; do for a in "${order[@]}"; do run $a $L $i; done; done
done | tee "$O/time.txt"
guard > "$O/guard_after.txt" 2>&1 || exit 3
rm -rf "$O"/off/as "$O"/1/as "$O"/fp4/as "$O"/q8/as
"$PY" -I "$TOOLS/n2b_sum.py" "$O" > "$O/report.txt" 2>&1; r=$?
cat "$O/report.txt"
echo DONE >> "$O/STATUS"
exit $r
