#!/usr/bin/env bash
# K24 (replay the full-block prefill graph; ASTRAL_PREFILL_REUSE=1, default off) on prototype $LAB/scratch/k24.
# Gates (written before any run; 04 K24 text):
#  ident  same binary, reuse unset vs 1, dump-final-logits with ASTRAL_DUMP_KINDS=prefill, byte-identical logits for every file:
#         f16 lengths 2048 2049 4096 4097 6144 10000 32768 65536; KV8 lengths 65537 130944 200704 (same manifest, one process per arm).
#         The "on" log must contain "K24 prefill graph reused", the "off" log must not.
#  draft  spec-generate with reuse unset vs 1: "spec tokens:" lines equal and marker present (on only): DSpark k 6 and DFlash2 k 7,
#         prompt 8192 and 32768 (f16, ASTRAL_SPEC_REPS=1).
#  time   generate n 2, 3 rounds, arm order swapped in even rounds, "prompt N tok in X s": f16 32768, KV8 130944, KV8 200704.
#         KEEP only if median(off) - median(on) > the larger max-min spread of the two arms at 32768, 130944 AND 200704.
#  mem    nvidia-smi memory.used, sampled every 2 s in one 200704 KV8 run per arm: on - off <= 128 MiB (one cached graph, bounded).
#  verdict  KEEP (candidate; t16_g2.sh before any default change) only if all gates hold; otherwise NO_BENEFIT (or FAIL if ident fails).
# usage: k24.sh
set -u
source "$HOME/inkling-lab-v3/env.sh"
AST="$LAB/scratch/k24/target/release/astral"; A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; PY="$LAB/venv/bin/python"
DS="$MODELS/inkling-native"; DF="$MODELS/dflash2"
O="$LAB/runs/k24/$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O"; echo "$O" > "$LAB/runs/k24/LATEST"
ids() { "$PY" -I -c "import json,sys; print(' '.join(map(str, json.load(open(sys.argv[1]))[int(sys.argv[3]):int(sys.argv[3])+int(sys.argv[2])])))" "$LAB/runs/t17/inputs/ids.json" "$1" "$2"; }
guard > "$O/guard_before.txt" 2>&1 || exit 3
{ sha256sum "$AST" "$A1"; git -C "$LAB/scratch/k24" log --oneline -2; date -u +%FT%TZ; } > "$O/identity.txt"
"$PY" -I - "$LAB/runs/t17/inputs/ids.json" "$O" <<'E'
import json, sys
ids = json.load(open(sys.argv[1]))
def line(name, lens, n):
    return name + "\t" + ",".join(map(str, lens)) + "\t" + " ".join(map(str, ids[:n]))
open(sys.argv[2] + "/m_f16.tsv", "w").write(line("f16", [2048, 2049, 4096, 4097, 6144, 10000, 32768, 65536], 65536) + "\n")
open(sys.argv[2] + "/m_kv8.tsv", "w").write(line("kv8", [65537, 130944, 200704], 200704) + "\n")
E
for mode in f16 kv8; do
  e=(X=1); [ $mode = kv8 ] && e=(ASTRAL_KV8=1)
  for m in off on; do
    r=(X=1); [ $m = on ] && r=(ASTRAL_PREFILL_REUSE=1)
    mkdir -p "$O/as_${mode}_$m"
    env "${e[@]}" "${r[@]}" ASTRAL_DUMP_KINDS=prefill timeout 1200 "$AST" dump-final-logits "$A1" "$O/m_${mode}.tsv" "$O/as_${mode}_$m" > "$O/as_${mode}_$m.log" 2>&1; echo "$mode $m rc=$? marker=$(grep -c 'K24 prefill graph reused' "$O/as_${mode}_$m.log")"
  done
  n=0; bad=0
  for f in "$O/as_${mode}_off"/*.f32; do n=$((n + 1)); cmp -s "$f" "$O/as_${mode}_on/$(basename "$f")" || bad=$((bad + 1)); done
  echo "ident $mode: $n files, $bad differ"
done > "$O/ident.txt" 2>&1; cat "$O/ident.txt"
for d in "DSpark $DS 6" "DFlash2 $DF 7"; do set -- $d
  for L in 8192 32768; do
    ids $L 0 > "$O/d$L.ids"
    for m in off on; do
      r=(X=1); [ $m = on ] && r=(ASTRAL_PREFILL_REUSE=1)
      env "${r[@]}" ASTRAL_SPEC_REPS=1 timeout 900 "$AST" spec-generate "$A1" "$2" $3 64 "@$O/d$L.ids" > "$O/spec_$1_${L}_$m.log" 2>&1
      echo "$1 $L $m rc=$? marker=$(grep -c 'K24 prefill graph reused' "$O/spec_$1_${L}_$m.log") tok=$(grep -o 'spec tokens: .*' "$O/spec_$1_${L}_$m.log" | sha256sum | cut -c1-16)"
    done
  done
done 2>&1 | tee "$O/spec.txt"
guard || exit 3
for L in 32768 130944 200704; do ids $L 0 > "$O/p$L.ids"; done
run() { local arm=$1 L=$2 i=$3; local r=(X=1) e=(X=1); [ $arm = on ] && r=(ASTRAL_PREFILL_REUSE=1); [ $L != 32768 ] && e=(ASTRAL_KV8=1)
  local log="$O/t_${L}_${arm}_${i}.log"
  env "${e[@]}" "${r[@]}" timeout 600 "$AST" generate "$A1" 2 "@$O/p$L.ids" > "$log" 2>&1
  echo "$i $arm $L rc=$? $(grep -oE 'prompt [0-9]+ tok in [0-9.]+ s' "$log") marker=$(grep -c 'K24 prefill graph reused' "$log") tok=$(grep '^tokens:' "$log" | sha256sum | cut -c1-16)"
}
for i in 1 2 3; do order=(off on); [ $((i % 2)) = 0 ] && order=(on off)
  for L in 32768 130944 200704; do for a in "${order[@]}"; do run $a $L $i; done; done
done | tee "$O/time.txt"
for m in off on; do r=(X=1); [ $m = on ] && r=(ASTRAL_PREFILL_REUSE=1)
  ( while true; do nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits; sleep 2; done ) > "$O/mem_$m.csv" & SM=$!
  env "${r[@]}" ASTRAL_KV8=1 timeout 600 "$AST" generate "$A1" 64 "@$O/p200704.ids" > "$O/mem_$m.log" 2>&1; echo "mem run $m rc=$?"
  kill $SM 2>/dev/null; echo "peak_$m=$(sort -n "$O/mem_$m.csv" | tail -1)"
done | tee "$O/mem.txt"
guard > "$O/guard_after.txt" 2>&1; echo "guard_after rc=$?"
rm -rf "$O"/as_*_on "$O"/as_*_off
echo K24_DONE
