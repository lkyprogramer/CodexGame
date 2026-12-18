#!/usr/bin/env bash
# Build and archive both binaries, then run historical 12-cell T59-B HTTP acceptance.
# The exit status requires the supervised lifecycles, historical matrix, and two candidate protocol cells.
# usage: t59.sh BASE_COMMIT CAND_COMMIT
#        t59.sh --prebuilt RUN_DIR BASE_COMMIT BASE_BINARY BASE_SHA256 CAND_COMMIT CAND_BINARY CAND_SHA256
set -u
source "$HOME/inkling-lab-v3/env.sh" || exit 2
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"
PY="$LAB/venv/bin/python"
port="${T59_PORT:-8794}"
if [ "${1:-}" = --prebuilt ]; then
  [ "$#" -eq 8 ] ||
    { echo "usage: t59.sh --prebuilt RUN_DIR BASE_COMMIT BASE_BINARY BASE_SHA256 CAND_COMMIT CAND_BINARY CAND_SHA256" >&2; exit 2; }
  O="$2"
  T=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd) || exit 2
  mkdir -- "$O" || exit 2
else
  O="$LAB/runs/t59/$(date -u +%Y%m%dT%H%M%SZ)"
  T="$LAB/pkg/tools"
  S="$LAB/scratch/t59"
  mkdir -p "$LAB/runs/t59" && mkdir "$O" || exit 2
fi

finish() {
  local rc="$1"
  trap - EXIT
  echo "$rc" > "$O/outer_exit_code.txt" || rc=1
  if [ "$rc" = 0 ]; then
    echo "rc=$rc T59_PASS"
  else
    echo "rc=$rc T59_FAIL"
  fi
  echo T59_DONE
  exit "$rc"
}
trap 'finish "$?"' EXIT
if [ "${1:-}" = --prebuilt ]; then
  guard || exit 3
  [ -f "$4" ] && [ -x "$4" ] && [ -f "$7" ] && [ -x "$7" ] ||
    { echo "prebuilt inputs must be executable regular files"; exit 2; }
  cp -- "$4" "$O/astral-base" && cp -- "$7" "$O/astral-cand" || exit 2
  printf '%s\n' "base $3 $5" "cand $6 $8" > "$O/identity.txt" || exit 2
  printf '%s\n' "mode=prebuilt" "tools=$T" "port=$port" > "$O/run_config.txt" || exit 2
else
  echo "$O" > "$LAB/runs/t59/LATEST" || exit 2
  [ -n "${1:-}" ] && [ -n "${2:-}" ] && [ "$#" = 2 ] &&
    [ "$1" = "$(cat "$S/base.commit")" ] && [ "$2" = "$(cat "$S/cand.commit")" ] ||
    { echo "arguments do not match $S/{base,cand}.commit"; exit 2; }

  guard || exit 3
  for w in base cand; do
    echo "== build $w $(cat "$S/$w.commit")"
    (
      cd "$S/$w" || exit 1
      export ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
      nice -n 10 cargo build --release && nice -n 10 cargo test --release -p astral-api
    ) > "$O/build-$w.log" 2>&1 || { cat "$O/build-$w.log"; exit 1; }
    cp "$S/$w/target/release/astral" "$O/astral-$w" || exit 1
    sha=$(sha256sum < "$O/astral-$w") || exit 1
    echo "$w $(cat "$S/$w.commit") ${sha%% *}" | tee -a "$O/identity.txt" || exit 1
  done
fi
guard || exit 3
"$PY" -I "$T/t59/t59_verdict.py" "$O" --check-identity > "$O/identity_check.txt" 2>&1 ||
  { cat "$O/identity_check.txt"; exit 2; }

stop_runner() {
  local rc="$1"
  trap '' INT TERM
  kill -TERM "$runner_pid" 2>/dev/null
  wait "$runner_pid" 2>/dev/null
  exit "$rc"
}
"$PY" -I "$T/t59/t59_runner.py" --output "$O" --tools "$T" --model "$A1" \
  --checkpoint "$MODELS/inkling-native" --port "$port" --ready-timeout "${T59_READY_TIMEOUT:-150}" &
runner_pid=$!
trap 'stop_runner 130' INT
trap 'stop_runner 143' TERM
wait "$runner_pid"
rc=$?
trap - INT TERM
guard || rc=3
if ! "$PY" -I "$T/t59/t59_verdict.py" "$O" > "$O/verdict.txt" 2>&1 && [ "$rc" = 0 ]; then
  rc=1
fi
cat "$O/verdict.txt" || exit 1
exit "$rc"
