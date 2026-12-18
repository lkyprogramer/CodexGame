#!/usr/bin/env bash
# T53 performance remeasurement. usage: t53.sh CUR OLD [parts]
# Each requested stage has a log and a result row. DONE means every selected stage passed.
set -euo pipefail
source "$HOME/inkling-lab-v3/env.sh"
CUR=$1; OLD=$2; PARTS=${3:-empty matrix prefill rows t21 trace}; REP=${REP:-3}
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"
PY="$LAB/venv/bin/python"; TOOLS=$(cd "$(dirname "$0")" && pwd)
DF="$MODELS/dflash2"; DS="$MODELS/inkling-native"; IDS="$LAB/runs/t17/inputs/ids.json"
LENS=${LENS:-1000 32768 65536 122624 130944 204800}
for part in $PARTS; do
  case $part in empty|matrix|prefill|rows|t21|trace|kv8|fill|pf) ;; *) echo "Unknown T53 part: $part" >&2; exit 2;; esac
done
[[ "$PARTS" =~ [[:alnum:]] && "$REP" =~ ^[1-9][0-9]*$ ]] || { echo "T53 needs parts and a positive REP" >&2; exit 2; }
if [[ " $PARTS " == *" matrix "* ]]; then
  seen=" "
  for L in $LENS; do
    case $L in 1000|2048|32768|65536|122624|130944|204800) ;; *) echo "Unsupported context length $L" >&2; exit 2;; esac
    [[ "$seen" != *" $L "* ]] || { echo "Duplicate context length $L" >&2; exit 2; }
    seen+="$L "
  done
  [[ "$seen" != " " ]] || { echo "Empty matrix LENS" >&2; exit 2; }
fi
O=${OUT:-$LAB/runs/t53/$(date -u +%Y%m%dT%H%M%SZ)}
mkdir -p "$(dirname "$O")" "$LAB/runs/t53"
mkdir "$O" || { echo "T53 requires a new output directory: $O" >&2; exit 2; }
O=$(cd "$O" && pwd)
st() { echo "$(date -u +%H:%M:%S) $*" | tee -a "$O/STATUS"; }
fail=0
trap 'rc=$?; if (( rc != 0 )); then st "FAILED rc=$rc"; fi' EXIT
st "START parts=[$PARTS] reps=$REP matrix_lens=[$LENS]"
printf '%s\n' "$O" > "$LAB/runs/t53/LATEST"
printf 'stage\trc\tvalidation_rc\tstate\n' > "$O/stages.tsv"

bin() { if [[ "$1" == cur ]]; then printf '%s\n' "$CUR"; else printf '%s\n' "$OLD"; fi; }
result() {
  local stage=$1 rc=$2 validation=$3 state=PASS
  if (( rc != 0 || validation != 0 )); then
    state=FAIL
    fail=1
  fi
  printf '%s\t%s\t%s\t%s\n' "$stage" "$rc" "$validation" "$state" >> "$O/stages.tsv"
}

checked() { # stage, then command
  local stage=$1 rc=0
  shift
  "$@" > "$O/$stage.log" 2>&1 || rc=$?
  result "$stage" "$rc" 0
  return "$rc"
}

artifact() {
  local stage=$1 path
  shift
  for path; do
    if [[ ! -s "$path" ]]; then
      printf 'missing or empty: %s\n' "$path" >> "$O/$stage.check.log"
      result "$stage" 0 1
      return 1
    fi
  done
  result "$stage" 0 0
}

identity_rc=0
guard > "$O/guard-start.log" 2>&1 || identity_rc=$?
result guard-start "$identity_rc" 0
(( identity_rc == 0 )) || exit 3
{
  sha256sum "$CUR" "$OLD"
  nvidia-smi --query-gpu=driver_version,memory.used --format=csv,noheader
  if [[ " $PARTS " == *" trace "* || " $PARTS " == *" pf "* ]]; then nsys --version; fi
  printf 'parts=%s\nreps=%s\nlengths=%s\n' "$PARTS" "$REP" "$LENS"
} > "$O/identity.txt" 2>&1

required=()
if [[ " $PARTS " == *" matrix "* ]]; then
  for L in $LENS; do required+=("$L"); done
fi
[[ " $PARTS " != *" prefill "* ]] || required+=(2048 32768)
[[ " $PARTS " != *" rows "* ]] || required+=(65536)
[[ " $PARTS " != *" trace "* ]] || required+=(1000 2048 32768 65536)
[[ " $PARTS " != *" kv8 "* ]] || required+=(32768 65536 122624)
[[ " $PARTS " != *" fill "* ]] || required+=(130944)
[[ " $PARTS " != *" pf "* ]] || required+=(33768 130944 204800)
if [[ -n "${required[*]:-}" ]]; then
  sha256sum "$IDS" >> "$O/identity.txt"
  if ! checked prompts "$PY" -I -c '
import json, pathlib, sys
ids = json.loads(pathlib.Path(sys.argv[1]).read_text())
for length in set(map(int, sys.argv[3:])):
    offset = 200000 if length == 1000 else 0
    selected = ids[offset:offset + length]
    if len(selected) != length or any(type(t) is not int or not 0 <= t < 2**32 for t in selected):
        sys.exit(f"invalid input slice at {offset}, expected {length} tokens")
    (pathlib.Path(sys.argv[2]) / f"p{length}.ids").write_text(" ".join(map(str, selected)) + "\n")
' "$IDS" "$O" "${required[@]}"; then exit 1; fi
fi

if [[ " $PARTS " == *" empty "* ]]; then
  if checked empty_build "$NVCC" -O2 -arch=sm_89 -o "$O/empty_chain" "$TOOLS/empty_chain.cu" &&
     artifact empty_binary "$O/empty_chain"; then
    rc=0; validation=0
    "$O/empty_chain" > "$O/empty.txt" 2>&1 || rc=$?
    "$PY" -I "$TOOLS/t53_validate.py" empty "$O/empty.txt" > "$O/empty.check.log" 2>&1 || validation=$?
    result empty "$rc" "$validation"
  fi
fi

timed() { # stage, mode, length, output tokens, optional warm length (0 disables), then argv
  local stage=$1 mode=$2 length=$3 n=$4 warm=$5 rc=0 validation=0
  shift 5
  local args=("$length" "$n")
  if (( warm > 0 )); then args+=("$warm"); fi
  "$@" > "$O/$stage.log" 2>&1 || rc=$?
  "$PY" -I "$TOOLS/t53_validate.py" "$mode" "$O/$stage.log" "${args[@]}" > "$O/$stage.check.log" 2>&1 || validation=$?
  result "$stage" "$rc" "$validation"
  (( rc == 0 && validation == 0 ))
}

# Poll the inference PID via NVML while it is present in the compute-app list.
# Each retained sample belongs to that PID. A missing sample fails this stage.
sample_memory() {
  local pid=$1 path=$2 sample
  : > "$path"
  while kill -0 "$pid" 2>/dev/null; do
    sample=$(nvidia-smi --query-compute-apps=pid,used_gpu_memory --format=csv,noheader,nounits) || return
    awk -F, -v pid="$pid" '$1 + 0 == pid && $2 ~ /^[[:space:]]*[0-9]+[[:space:]]*$/ && $2 + 0 > 0 { print $2 + 0 }' <<< "$sample" >> "$path"
    sleep 0.2
  done
}

gpu_timed() { # stage, mode, prompt length, output tokens, then argv
  local stage=$1 mode=$2 length=$3 n=$4 rc=0 validation=0 monitor_rc=0 work monitor
  shift 4
  "$@" > "$O/$stage.log" 2>&1 & work=$!
  sample_memory "$work" "$O/$stage.mem" > "$O/$stage.mem.log" 2>&1 & monitor=$!
  wait "$work" || rc=$?
  wait "$monitor" || monitor_rc=$?
  "$PY" -I "$TOOLS/t53_validate.py" "$mode" "$O/$stage.log" "$length" "$n" > "$O/$stage.check.log" 2>&1 || validation=$?
  result "$stage" "$rc" "$validation"
  if [[ ! -s "$O/$stage.mem" ]]; then
    echo 'no positive samples for the active inference PID' >> "$O/$stage.mem.log"
    result "$stage-memory" "$monitor_rc" 1
  else
    result "$stage-memory" "$monitor_rc" 0
  fi
  (( rc == 0 && validation == 0 && monitor_rc == 0 )) && [[ -s "$O/$stage.mem" ]]
}

memory_summary() {
  local stage=$1 peak
  peak=$(sort -n "$O/$stage.mem" | tail -1)
  printf '%s | sampled peak %s MiB\n' "$(cat "$O/$stage.check.log")" "$peak"
}

matrix_cell() { # arm draft prompt rep
  local a=$1 d=$2 length=$3 r=$4 stage="m_$1_$2_$3_$4" n=128 dir k mode=plain
  local argv=() env_args=(env -u ASTRAL_KV8 -u ASTRAL_SPEC_NO_CHECK)
  if (( length >= 130944 )); then n=256; env_args+=(ASTRAL_KV8=1); fi
  case $d in df2) dir=$DF; k=7;; dsp) dir=$DS; k=6;; esac
  if [[ "$d" == plain ]]; then
    argv=("${env_args[@]}" "$(bin "$a")" generate "$A1" "$n" "@$O/p$length.ids")
  else
    mode=spec
    argv=("${env_args[@]}" ASTRAL_SPEC_REPS=1 "$(bin "$a")" spec-generate "$A1" "$dir" "$k" "$n" "@$O/p$length.ids")
  fi
  if gpu_timed "$stage" "$mode" "$length" "$n" "${argv[@]}"; then
    printf '%s %s %s %s rc=0 %s\n' "$a" "$d" "$length" "$r" "$(memory_summary "$stage")" >> "$O/matrix.txt.pending"
  fi
}

if [[ " $PARTS " == *" matrix "* ]]; then
  for (( r=1; r <= REP; r++ )); do
    for L in $LENS; do
      for d in plain df2 dsp; do
        if [[ "$d" == dsp && "$L" == 122624 ]]; then
          for a in cur old; do
            printf 'm_%s_%s_%s_%s\t-\t-\tSKIP_DRAFT_LIMIT\n' "$a" "$d" "$L" "$r" >> "$O/stages.tsv"
          done
          continue
        fi
        if (( r % 2 )); then arms=(cur old); else arms=(old cur); fi
        for a in "${arms[@]}"; do matrix_cell "$a" "$d" "$L" "$r"; done
      done
    done
  done
fi

if [[ " $PARTS " == *" kv8 "* ]]; then
  for (( r=1; r <= REP; r++ )); do
    if (( r % 2 )); then formats=(f16 kv8); else formats=(kv8 f16); fi
    for L in 32768 65536 122624; do
      for format in "${formats[@]}"; do
        e=(env -u ASTRAL_KV8 ASTRAL_CTX=$((L + 256)))
        if [[ "$format" == kv8 ]]; then e+=(ASTRAL_KV8=1); fi
        stage="plain_${L}_${format}_$r"
        if gpu_timed "$stage" plain "$L" 128 "${e[@]}" "$CUR" generate "$A1" 128 "@$O/p$L.ids"; then
          printf '%s %s %s plain rc=0 %s\n' "$L" "$format" "$r" "$(memory_summary "$stage")" >> "$O/kv8.txt.pending"
        fi
        stage="df2_${L}_${format}_$r"
        if gpu_timed "$stage" spec-no-check "$L" 128 "${e[@]}" ASTRAL_SPEC_REPS=1 ASTRAL_SPEC_NO_CHECK=1 "$CUR" spec-generate "$A1" "$DF" 7 128 "@$O/p$L.ids"; then
          printf '%s %s %s df2 rc=0 %s\n' "$L" "$format" "$r" "$(memory_summary "$stage")" >> "$O/kv8.txt.pending"
        fi
      done
    done
  done
fi

if [[ " $PARTS " == *" prefill "* ]]; then
  for (( r=1; r <= REP; r++ )); do for a in cur old; do for n in 2048 32768 130944; do
    env_args=(env -u ASTRAL_KV8)
    if (( n == 130944 )); then env_args+=(ASTRAL_KV8=1); fi
    P=$(( n < 32768 ? n : 32768 )); stage="prefill_${a}_${n}_$r"
    if timed "$stage" prefill "$P" 2 "$n" "${env_args[@]}" ASTRAL_CTX=$((n + 64)) ASTRAL_WARM_PREFILL="$n" "$(bin "$a")" generate "$A1" 2 "@$O/p$P.ids"; then
      printf '%s %s %s %s\n' "$a" "$n" "$r" "$(cat "$O/$stage.check.log")" >> "$O/prefill.txt.pending"
    fi
  done; done; done
fi

if [[ " $PARTS " == *" rows "* ]]; then
  for (( r=1; r <= REP; r++ )); do for m in 1 4; do
    stage="rows_${m}_$r"
    if timed "$stage" spec 65536 128 0 env -u ASTRAL_KV8 -u ASTRAL_SPEC_NO_CHECK ASTRAL_ATTN_ROWS="$m" ASTRAL_SPEC_REPS=1 "$CUR" spec-generate "$A1" "$DF" 7 128 "@$O/p65536.ids"; then
      printf 'rows %s %s %s\n' "$m" "$r" "$(cat "$O/$stage.check.log")" >> "$O/rows.txt.pending"
    fi
  done; done
fi

if [[ " $PARTS " == *" fill "* ]]; then
  for (( r=1; r <= REP; r++ )); do
    if (( r % 2 )); then arms=(cur old); else arms=(old cur); fi
    for a in "${arms[@]}"; do
      stage="dsp_130944_${a}_$r"
      if timed "$stage" spec 130944 256 0 env -u ASTRAL_SPEC_NO_CHECK ASTRAL_KV8=1 ASTRAL_SPEC_REPS=1 "$(bin "$a")" spec-generate "$A1" "$DS" 6 256 "@$O/p130944.ids"; then
        printf 'dsp 130944 %s %s rc=0 %s\n' "$a" "$r" "$(cat "$O/$stage.check.log")" >> "$O/fill.txt.pending"
      fi
    done
  done
fi

if [[ " $PARTS " == *" t21 "* ]]; then
  for (( r=1; r <= REP; r++ )); do
    if (( r % 2 )); then arms=(cur old); else arms=(old cur); fi
    for a in "${arms[@]}"; do
      stage="t21_${a}_$r"
      if checked "$stage" env AST="$(bin "$a")" OUTROOT="$O/$stage" DRAFT="$DF" ALT="$DS" ALT_FROM=4096 CONFIGS=burst REPS=1 bash "$TOOLS/../t21/t21_cost.sh"; then
        checked "$stage-check" "$PY" -I "$TOOLS/t53_validate.py" t21 "$O/$stage.log" "$O/$stage" || continue
        printf 't21 %s %s rc=0 %s\n' "$a" "$r" "$(cat "$O/$stage-check.log")" >> "$O/t21.txt.pending"
      fi
    done
  done
fi

trace_export() {
  local stage=$1
  checked "$stage-export" nsys export --type sqlite -o "$O/$stage.sqlite" "$O/$stage.nsys-rep" &&
    artifact "$stage-sqlite" "$O/$stage.sqlite" &&
    checked "$stage-sqlite-check" "$PY" -I "$TOOLS/t53_validate.py" trace-db "$O/$stage.sqlite"
}

if [[ " $PARTS " == *" trace "* ]]; then
  for L in 1000 65536; do
    n=256; if (( L == 65536 )); then n=64; fi
    for mode in node graph; do
      stage="tr_${L}_$mode"
      if timed "$stage" plain "$L" "$n" 0 nsys profile --trace=cuda --cuda-graph-trace="$mode" --sample=none --cpuctxsw=none -o "$O/$stage" "$CUR" generate "$A1" "$n" "@$O/p$L.ids" &&
         artifact "$stage-profile" "$O/$stage.nsys-rep" && trace_export "$stage" && [[ "$mode" == node ]]; then
        checked "kern_$L" "$PY" -I "$TOOLS/../t16/t16_kernels.py" "$O/$stage.sqlite" &&
          artifact "kern_$L-report" "$O/kern_$L.log" || continue
        cp "$O/kern_$L.log" "$O/kern_$L.txt"
        checked "gaps_$L" "$PY" -I "$TOOLS/t53_gaps.py" "$O/$stage.sqlite" --json "$O/gaps_$L.json" &&
          artifact "gaps_$L-report" "$O/gaps_$L.log" "$O/gaps_$L.json" || continue
        cp "$O/gaps_$L.log" "$O/gaps_$L.txt"
      fi
    done
    if timed "plain_untraced_$L" plain "$L" 256 0 "$CUR" generate "$A1" 256 "@$O/p$L.ids"; then
      cp "$O/plain_untraced_$L.check.log" "$O/plain_untraced_$L.txt"
    fi
  done
  for L in 1000 32768; do
    for d in df2 dsp; do
      if [[ "$d" == dsp ]]; then dir=$DS; k=6; else dir=$DF; k=7; fi
      stage="sp_${L}_$d"
      if timed "$stage" spec-trace "$L" 256 0 env ASTRAL_SPEC_NO_CHECK=1 ASTRAL_SPEC_REPS=1 nsys profile --trace=cuda --cuda-graph-trace=node --sample=none --cpuctxsw=none -o "$O/$stage" "$CUR" spec-generate "$A1" "$dir" "$k" 256 "@$O/p$L.ids" &&
         artifact "$stage-profile" "$O/$stage.nsys-rep" && trace_export "$stage"; then
        checked "spk_${L}_$d" "$PY" -I "$TOOLS/../t16/t16_round_kernels.py" "$O/$stage.sqlite" "$(cat "$O/$stage.check.log")" &&
          artifact "spk_${L}_$d-report" "$O/spk_${L}_$d.log" || continue
        cp "$O/spk_${L}_$d.log" "$O/spk_${L}_$d.txt"
      fi
    done
  done
  for L in 2048 32768; do
    stage="pf_$L"
    if timed "$stage" plain "$L" 1 0 nsys profile --trace=cuda --sample=none --cpuctxsw=none -o "$O/$stage" "$CUR" generate "$A1" 1 "@$O/p$L.ids" &&
       artifact "$stage-profile" "$O/$stage.nsys-rep" &&
       checked "$stage-stats" nsys stats -r cuda_gpu_kern_sum -f csv -o "$O/$stage" "$O/$stage.nsys-rep"; then
      checked "$stage-report" "$PY" -I "$TOOLS/t53_validate.py" trace-csv "$O/${stage}_cuda_gpu_kern_sum.csv" || continue
    fi
  done
fi
if [[ " $PARTS " == *" pf "* ]]; then
  for L in 33768 130944 204800; do
    env_args=(env -u ASTRAL_KV8 -u ASTRAL_WARM_PREFILL -u ASTRAL_CTX -u ASTRAL_NO_PREFILL)
    if (( L >= 130944 )); then env_args+=(ASTRAL_KV8=1); fi
    for (( r=1; r <= REP; r++ )); do
      stage="plain_$L.$r"
      if timed "$stage" plain "$L" 1 0 "${env_args[@]}" "$CUR" generate "$A1" 1 "@$O/p$L.ids"; then
        printf '%s unprofiled %s %s\n' "$L" "$r" "$(cat "$O/$stage.check.log")" >> "$O/pf.txt.pending"
      fi
    done
    stage="pf_$L"
    if timed "$stage" plain "$L" 1 0 "${env_args[@]}" nsys profile --trace=cuda --sample=none --cpuctxsw=none -o "$O/$stage" "$CUR" generate "$A1" 1 "@$O/p$L.ids" &&
       artifact "$stage-profile" "$O/$stage.nsys-rep" && trace_export "$stage" &&
       checked "$stage-api" "$PY" -I "$TOOLS/t53_api.py" prefill "$O/$stage.sqlite"; then
      printf '%s nsys %s\n' "$L" "$(cat "$O/$stage.check.log")" >> "$O/pf.txt.pending"
      sed "s/^/$L /" "$O/$stage-api.log" >> "$O/pf.txt.pending"
    fi
  done
fi

checked guard-end guard || exit 3
(( fail == 0 )) || exit 1
for summary in matrix prefill rows t21 kv8 fill pf; do
  if [[ -f "$O/$summary.txt.pending" ]]; then mv "$O/$summary.txt.pending" "$O/$summary.txt"; fi
done
st DONE
