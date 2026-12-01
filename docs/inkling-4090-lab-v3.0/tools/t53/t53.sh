#!/usr/bin/env bash
# T53 performance remeasurement, cur vs old, two binaries given by path. Parts: matrix (plain and
# spec at each length, N_REP alternating rounds), prefill (warm prefill 2K / 32K / 128K), t21
# (mixed load burst, DFlash2 + DSpark), trace (nsys, cur only), empty (empty kernel chain).
# usage: t53.sh CUR OLD [parts]
set -u
source "$HOME/inkling-lab-v3/env.sh"
CUR=$1; OLD=$2; PARTS=${3:-empty matrix prefill rows t21 trace}; REP=${REP:-3}
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; PY="$LAB/venv/bin/python"
DF="$MODELS/dflash2"; DS="$MODELS/inkling-native"; IDS="$LAB/runs/t17/inputs/ids.json"
O=${OUT:-$LAB/runs/t53/$(date -u +%Y%m%dT%H%M%SZ)}; mkdir -p "$O"; echo "$O" > "$LAB/runs/t53/LATEST"
bin() { [ "$1" = cur ] && echo "$CUR" || echo "$OLD"; }
st() { echo "$(date -u +%H:%M:%S) $1" | tee -a "$O/STATUS"; }
guard || exit 3
{ sha256sum "$CUR" "$OLD"; nvidia-smi --query-gpu=driver_version,memory.used --format=csv,noheader; nsys --version; } > "$O/identity.txt"
ids() { "$PY" -I -c "import json,sys; print(' '.join(map(str, json.load(open(sys.argv[1]))[int(sys.argv[3]):int(sys.argv[3])+int(sys.argv[2])])))" "$IDS" $1 $2; }
for n in 2048 32768 65536 122624 130944 204800; do ids $n 0 > "$O/p$n.ids"; done
ids 1000 200000 > "$O/p1000.ids"   # same 1K prompt as k18_remeasure
mem() { nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 200 > "$1" & MP=$!; }
peak() { kill $MP 2>/dev/null; wait $MP 2>/dev/null; sort -n "$1" | tail -1; }

if [[ " $PARTS " == *" empty "* ]]; then
  "$NVCC" -O2 -arch=sm_89 -o "$O/empty_chain" "$LAB/pkg/tools/t53/empty_chain.cu" > "$O/empty_build.log" 2>&1 && "$O/empty_chain" > "$O/empty.txt" 2>&1; st "empty rc=$?"; cat "$O/empty.txt"
fi

# One cell: plain decode, or spec-generate (which also decodes plainly and checks equality).
cell() {  # arm draft L rep
  local a=$1 d=$2 L=$3 r=$4 out="$O/m_$1_$2_$3_$4.log" dir k n e=(X=1); n=128
  [ $L -ge 130944 ] && n=256
  [ $L = 130944 ] && e=(ASTRAL_KV8=1)
  case $d in df2) dir=$DF; k=7;; dsp) dir=$DS; k=6;; esac
  mem "$out.mem"
  if [ $d = plain ]; then env "${e[@]}" "$(bin $a)" generate "$A1" $n "@$O/p$L.ids" > "$out" 2>&1
  else env "${e[@]}" ASTRAL_SPEC_REPS=1 "$(bin $a)" spec-generate "$A1" "$dir" $k $n "@$O/p$L.ids" > "$out" 2>&1; fi
  local rc=$?
  echo "$a $d $L $r rc=$rc $(grep -E "^prompt|^run 0" "$out" | cut -c1-260) | $(grep -E "^plain decode" "$out") | peak $(peak "$out.mem")" | tee -a "$O/matrix.txt"
}
if [[ " $PARTS " == *" matrix "* ]]; then
  for r in $(seq $REP); do
    for L in ${LENS:-1000 32768 65536 122624 130944 204800}; do
      for d in plain df2 dsp; do
        [ $d = dsp ] && [ $L = 122624 ] && continue   # draft K/V limit (T25): DSpark stops at 114688
        [ $d = dsp ] && [ $L = 130944 ] && continue   # same limit
        [ $((r % 2)) = 1 ] && arms="cur old" || arms="old cur"
        for a in $arms; do cell $a $d $L $r; done
      done
    done
    st "matrix round $r done"
  done
fi

if [[ " $PARTS " == *" prefill "* ]]; then
  for r in $(seq $REP); do for a in cur old; do for n in 2048 32768 130944; do
    e=(X=1); [ $n = 130944 ] && e=(ASTRAL_KV8=1); P=$(( n < 32768 ? n : 32768 ))
    t=$(env "${e[@]}" ASTRAL_CTX=$((n + 64)) ASTRAL_WARM_PREFILL=$n "$(bin $a)" generate "$A1" 2 "@$O/p$P.ids" 2>&1 | grep -E "^prefill [0-9]+ tokens")
    echo "$a $n $r $t" | tee -a "$O/prefill.txt"
  done; done; done
  st "prefill done"
fi

if [[ " $PARTS " == *" rows "* ]]; then   # 64K attention rows per block, 1 vs 4
  for r in $(seq $REP); do for m in 1 4; do
    env ASTRAL_ATTN_ROWS=$m ASTRAL_SPEC_REPS=1 "$CUR" spec-generate "$A1" "$DF" 7 128 "@$O/p65536.ids" > "$O/rows_${m}_$r.log" 2>&1
    echo "rows $m $r $(grep -E '^run 0' "$O/rows_${m}_$r.log" | grep -oE 'decode [0-9]+ tok in [0-9.]+ s = [0-9.]+ tok/s') $(grep -oE 'plain decode [0-9]+ tok at [0-9.]+ tok/s' "$O/rows_${m}_$r.log")" | tee -a "$O/rows.txt"
  done; done
  st "rows done"
fi

if [[ " $PARTS " == *" t21 "* ]]; then
  for a in cur old; do for r in 1 2 3; do
    AST="$(bin $a)" OUTROOT="$O/t21_$a" DRAFT="$DF" ALT="$DS" ALT_FROM=4096 CONFIGS=burst REPS=1 bash "$LAB/pkg/tools/t21/t21_cost.sh" > "$O/t21_${a}_$r.log" 2>&1
    echo "t21 $a $r rc=$? $(tail -3 "$O/t21_${a}_$r.log" | tr '\n' ' ')" | tee -a "$O/t21.txt"
  done; done
  st "t21 done"
fi

if [[ " $PARTS " == *" trace "* ]]; then
  for L in 1000 65536; do
    for mode in node graph; do
      nsys profile --trace=cuda --cuda-graph-trace=$mode --sample=none --cpuctxsw=none -f true -o "$O/tr_${L}_$mode" "$CUR" generate "$A1" $([ $L = 1000 ] && echo 256 || echo 64) "@$O/p$L.ids" > "$O/tr_${L}_$mode.log" 2>&1
      nsys export --type sqlite -o "$O/tr_${L}_$mode.sqlite" -f true "$O/tr_${L}_$mode.nsys-rep" > /dev/null 2>&1
    done
    "$PY" -I "$LAB/pkg/tools/t16/t16_kernels.py" "$O/tr_${L}_node.sqlite" > "$O/kern_$L.txt" 2>&1; head -40 "$O/kern_$L.txt"
    "$PY" -I "$LAB/pkg/tools/t53/t53_gaps.py" "$O/tr_${L}_node.sqlite" --json "$O/gaps_$L.json" > "$O/gaps_$L.txt" 2>&1; head -8 "$O/gaps_$L.txt"
    "$CUR" generate "$A1" 256 "@$O/p$L.ids" 2>&1 | grep -E '^prompt' | tee "$O/plain_untraced_$L.txt"
  done
  for L in 1000 32768; do
    for d in df2 dsp; do
      [ $d = dsp ] && { dir=$DS; k=6; } || { dir=$DF; k=7; }
      ASTRAL_SPEC_NO_CHECK=1 ASTRAL_SPEC_REPS=1 nsys profile --trace=cuda --cuda-graph-trace=node --sample=none --cpuctxsw=none -f true -o "$O/sp_${L}_$d" "$CUR" spec-generate "$A1" "$dir" $k 256 "@$O/p$L.ids" > "$O/sp_${L}_$d.log" 2>&1
      nsys export --type sqlite -o "$O/sp_${L}_$d.sqlite" -f true "$O/sp_${L}_$d.nsys-rep" > /dev/null 2>&1
      "$PY" -I "$LAB/pkg/tools/t16/t16_round_kernels.py" "$O/sp_${L}_$d.sqlite" "$(grep -oE '[0-9]+ rounds' "$O/sp_${L}_$d.log" | head -1 | cut -d' ' -f1)" > "$O/spk_${L}_$d.txt" 2>&1; head -14 "$O/spk_${L}_$d.txt"
    done
  done
  for L in 2048 32768; do
    nsys profile --trace=cuda --sample=none --cpuctxsw=none -f true -o "$O/pf_$L" "$CUR" generate "$A1" 1 "@$O/p$L.ids" > "$O/pf_$L.log" 2>&1 || true
    nsys stats -r cuda_gpu_kern_sum -f csv -o "$O/pf_$L" "$O/pf_$L.nsys-rep" > /dev/null 2>&1; head -12 "$O"/pf_$L*kern_sum.csv
  done
  rm -f "$O"/*.sqlite
  st "trace done"
fi
guard || exit 3
st DONE
