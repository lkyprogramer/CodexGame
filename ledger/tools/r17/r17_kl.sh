#!/usr/bin/env bash
# R17 step 1 (v3.0.150): quality of the reduced-depth prefill. Astral serving path (dump-logits with
# ASTRAL_DUMP_PREFILL=1: batched prefill to FIRST = L - 1024, then decode steps) on the first L tokens
# of the T17 corpus, the last 1023 positions scored, three ways per model and length:
#   ref  the default (every pass in the prefill);
#   r2   ASTRAL_PREFILL_PASSES=2: the prompt runs passes 1-2, pass 3 takes pass 2's K/V and conv;
#   t1k  ASTRAL_TMAX=1024 (another prefill chunking): the noise reference, as T44 kl128.
# A1 at 8192, 32768, 130944; A4 at 8192, 32768 (diagnostic). t25_kld.py pairs ref = r2, ref = t1k.
# Verdict by r17_sum.py against r17_contract.json.
# usage: r17_kl.sh <astral binary> <package dir>
set -u
source "$HOME/inkling-lab-v3/env.sh"
AST="${1:?binary}"; PKG="${2:?package dir}"
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; A4="$MODELS/varloop-native"
PY="$LAB/venv/bin/python"; I="$LAB/runs/t17/inputs"
O="$LAB/runs/r17/$(date -u +%Y%m%dT%H%M%SZ)-kl"; mkdir -p "$O"; echo "$O" > "$LAB/runs/r17/LATEST"
st() { echo "$(date -u +%FT%TZ) $1 rc=$2" >> "$O/STATUS"; }
guard || { st guard-start 3; exit 3; }
st guard-start 0
sha256sum "$AST" "$I/ids.json" > "$O/identity.txt"
for spec in "a1 8192" "a1 32768" "a1 130944" "a4 8192" "a4 32768"; do
  read -r m L <<< "$spec"
  M=$A1; [ "$m" = a4 ] && M=$A4
  "$PY" -I - "$I/ids.json" "$L" "$O/base$L.bin" <<'EOF'
import json, struct, sys
ids = json.load(open(sys.argv[1]))[:int(sys.argv[2])]
with open(sys.argv[3], "wb") as f:
    f.write(b"_logits_" + struct.pack("<iii", len(ids), 200058, 1) + struct.pack("<%dI" % len(ids), *ids))
EOF
  st "base-$L" $?
  for arm in ref r2 t1k; do
    e=(X=1); [ $arm = r2 ] && e=(ASTRAL_PREFILL_PASSES=2); [ $arm = t1k ] && e=(ASTRAL_TMAX=1024)
    env "${e[@]}" ASTRAL_DUMP_FIRST=$((L - 1024)) ASTRAL_DUMP_PREFILL=1 "$AST" dump-logits "$M" "$O/base$L.bin" "$O/$m-$arm-$L.bin" > "$O/$m-$arm-$L.log" 2>&1
    st "$m-$arm-$L" $?
  done
  "$PY" -I "$PKG/tools/t25/t25_kld.py" "$O/kl-$m-$L.json" "bin:$O/$m-ref-$L.bin=bin:$O/$m-r2-$L.bin" "bin:$O/$m-ref-$L.bin=bin:$O/$m-t1k-$L.bin" > "$O/kl-$m-$L.txt" 2>&1
  st "kl-$m-$L" $?
  ( cd "$O" && sha256sum "$m"-*-"$L".bin >> bins.sha256 ); rm -f "$O/$m"-*-"$L".bin "$O"/kl-"$m"-"$L".json.*.npz
done
rm -f "$O"/base*.bin
guard; st guard-end $?
"$PY" -I "$PKG/tools/r17/r17_sum.py" "$O" "$PKG/tools/r17/r17_contract.json" > "$O/verdict.txt" 2>&1; st sum $?
echo DONE >> "$O/STATUS"
cat "$O/verdict.txt"
