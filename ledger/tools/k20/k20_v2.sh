#!/usr/bin/env bash
# K20 v2. Why: v1 (k20.sh, commit 5af39ce) used a looser speed gate (decode step time >= 1%) than 04's K20 row, did not measure the
# global visit or the whole request, and its long-context token check lost its logs (a file name bug in a helper). v1 stays as is.
# Gates (written before any v2 run; the 04 text: bit-identical, global visit <= -10%, whole request beyond noise, else NO_BENEFIT):
#  ident  t45-diff with ASTRAL_ATTN_HEADS3=1, KV8, p = 130936 and 200696, k 7, plus f16 p = 65528: rc 0 and the log must hold
#         "K20 heads3 path taken" (otherwise the run proves nothing). Same token list (all rounds) for HEADS3 unset / 1 at 65536 f16
#         (n 256), 130944 and 200704 KV8 (n 256 and 1024).
#  visit  nsys node trace, 64 tokens, KV8 130944 and 200704: time per astral_ink_attn_split*_kv8 call that serves the 8 global slots
#         of a step, HEADS3 = 1 vs unset <= -10%.
#  req    wall time of a whole cold request (prefill + decode as printed by generate), n = 256 and 1024, 3 rounds, arm order swapped
#         in even rounds; gain (median off - median on) must exceed the larger max-min spread of the two arms, at 130944 and 200704 KV8,
#         for n = 256 and for n = 1024. 65536 f16 (n 256) is reported, not gated (no K20 claim there).
#  verdict  KEEP (candidate; t16_g2.sh before any default change) only if every gate above holds; otherwise NO_BENEFIT. Decode-only
#         tok/s is reported in both cases. The default stays off.
# usage: k20_v2.sh   (reads nothing from v1 but the ids source)
set -u
source "$HOME/inkling-lab-v3/env.sh"
AST="$LAB/scratch/k20/target/release/astral"; A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; PY="$LAB/venv/bin/python"
O="$LAB/runs/k20/$(date -u +%Y%m%dT%H%M%SZ)-v2"; mkdir -p "$O"; echo "$O" > "$LAB/runs/k20/LATEST_V2"
ids() { "$PY" -I -c "import json,sys; print(' '.join(map(str, json.load(open(sys.argv[1]))[int(sys.argv[3]):int(sys.argv[3])+int(sys.argv[2])])))" "$LAB/runs/t17/inputs/ids.json" "$1" "$2"; }
guard > "$O/guard_before.txt" 2>&1 || exit 3
{ sha256sum "$AST" "$A1"; git -C "$LAB/scratch/k20" log --oneline -2; date -u +%FT%TZ; } > "$O/identity.txt"
for L in 65536 130944 200704; do ids $L 0 > "$O/p$L.ids"; done
# ident: t45-diff on the heads3 path at long positions
ids 65536 0 > "$O/d65536.ids"; ids 130944 0 > "$O/d130944.ids"; ids 200704 0 > "$O/d200704.ids"
t45() {
  local mode=$1 p=$2 f=$3; local e=(X=1); [ $mode = kv8 ] && e=(ASTRAL_KV8=1)
  env "${e[@]}" ASTRAL_ATTN_HEADS3=1 timeout 900 "$AST" t45-diff "$A1" $p 7 "@$O/$f" > "$O/t45_${mode}_$p.txt" 2>&1; local r=$?
  echo "t45 $mode p=$p rc=$r marker=$(grep -c 'K20 heads3 path' "$O/t45_${mode}_$p.txt") $(tail -1 "$O/t45_${mode}_$p.txt" | cut -c1-100)"
}
{ t45 kv8 130936 d130944.ids; t45 kv8 200696 d200704.ids; t45 f16 65528 d65536.ids; } 2>&1 | tee "$O/ident.txt"
# request times and tokens, 3 rounds, arm order swapped in even rounds
run() {
  local arm=$1 L=$2 n=$3 i=$4; local h=(X=1) e=(X=1)
  [ $arm = on ] && h=(ASTRAL_ATTN_HEADS3=1)
  [ $L != 65536 ] && e=(ASTRAL_KV8=1)
  local log="$O/gen_${L}_${n}_${arm}_${i}.log"
  env "${e[@]}" "${h[@]}" timeout 600 "$AST" generate "$A1" $n "@$O/p$L.ids" > "$log" 2>&1; local r=$?
  echo "$i $arm $L $n rc=$r $(grep -oE 'prompt [0-9]+ tok in [0-9.]+ s; decode [0-9]+ tok at [0-9.]+ tok/s' "$log") marker=$(grep -c 'K20 heads3 path' "$log") tok=$(grep '^tokens:' "$log" | sha256sum | cut -c1-16)"
}
for i in 1 2 3; do
  order=(off on); [ $((i % 2)) = 0 ] && order=(on off)
  for spec in "65536 256" "130944 256" "130944 1024" "200704 256" "200704 1024"; do set -- $spec; for arm in "${order[@]}"; do run $arm $1 $2 $i; done; done
done | tee "$O/req.txt"
# nsys per-kernel times, 64 tokens, KV8 130944 / 200704, both arms
for L in 130944 200704; do for arm in off on; do
  h=(X=1); [ $arm = on ] && h=(ASTRAL_ATTN_HEADS3=1)
  env ASTRAL_KV8=1 ASTRAL_CTX=$((L + 320)) "${h[@]}" timeout 900 nsys profile --trace=cuda --cuda-graph-trace=node --sample=none --cpuctxsw=none -f true -o "$O/ns_${L}_$arm" "$AST" generate "$A1" 64 "@$O/p$L.ids" > "$O/ns_${L}_$arm.log" 2>&1; echo "nsys $L $arm rc=$?"
  nsys stats -r cuda_gpu_kern_sum -f csv -o "$O/ns_${L}_$arm" "$O/ns_${L}_$arm.nsys-rep" > /dev/null 2>&1
  rm -f "$O/ns_${L}_$arm.nsys-rep" "$O/ns_${L}_$arm.sqlite"
done; done 2>&1 | tee "$O/ns.txt"
guard > "$O/guard_after.txt" 2>&1; echo "guard_after rc=$?"
echo K20V2_DONE
