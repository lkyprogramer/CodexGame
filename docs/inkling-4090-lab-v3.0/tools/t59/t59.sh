#!/usr/bin/env bash
# T59-B HTTP validation. Builds the base and the candidate from source trees placed at
# $LAB/scratch/t59/{base,cand} (git archive of the fork commits), archives both binaries, and runs
# t59b_http.py, t59_http.py and t50_http.py against a server with and without a draft.
# The exit status is the acceptance: t59_verdict.py checks every cell (the candidate passes all of
# them, the base fails exactly its registered checks, nothing is missing). T59_DONE only ends the log.
# usage: t59.sh BASE_COMMIT CAND_COMMIT
set -u
source "$HOME/inkling-lab-v3/env.sh"
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; PY="$LAB/venv/bin/python"
O="$LAB/runs/t59/$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$LAB/runs/t59" && mkdir "$O" || exit 2; echo "$O" > "$LAB/runs/t59/LATEST"; rc=0
T="$LAB/pkg/tools"; S="$LAB/scratch/t59"; PORT=8794
[ "${1:-}" = "$(cat "$S/base.commit")" ] && [ "${2:-}" = "$(cat "$S/cand.commit")" ] || { echo "arguments do not match $S/{base,cand}.commit"; exit 2; }
guard || exit 3
for w in base cand; do
  echo "== build $w $(cat "$S/$w.commit")"
  ( cd "$S/$w" && export ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" && set -o pipefail \
    && nice -n 10 cargo build --release 2>&1 | grep -E "^(error|warning: unused)|-->|Finished" && nice -n 10 cargo test --release -p astral-api 2>&1 | grep -E "^test result|FAILED|panicked|^error" | head -8 ) || { echo "build $w failed"; rc=1; continue; }
  cp "$S/$w/target/release/astral" "$O/astral-$w" || { rc=1; continue; }
  sha256sum "$O/astral-$w"; echo "$w $(cat "$S/$w.commit") $(sha256sum < "$O/astral-$w" | cut -d' ' -f1)" >> "$O/identity.txt"
done
guard || exit 3
[ $rc = 0 ] || { echo "rc=$rc T59_FAIL"; echo T59_DONE; exit $rc; }
for w in base cand; do for mode in draft plain; do
  d=(); [ $mode = plain ] && d=(--no-draft)
  curl -s -m 2 -o /dev/null "http://127.0.0.1:$PORT/" && { echo "$w $mode port $PORT is already served"; rc=1; continue; }
  "$O/astral-$w" serve "$A1" --checkpoint "$MODELS/inkling-native" "${d[@]}" --host 127.0.0.1 --ctx 16384 --port $PORT > "$O/serve-$w-$mode.log" 2>&1 & SP=$!
  up=0; for i in $(seq 1 150); do curl -sf "http://127.0.0.1:$PORT/v1/models" > /dev/null && kill -0 $SP 2>/dev/null && { up=1; break; }; kill -0 $SP 2>/dev/null || break; sleep 1; done
  if [ $up = 1 ]; then
    for t in t59b:t59/t59b_http.py t59a:t59/t59_http.py t50:t50/t50_http.py; do
      "$PY" -I "$T/${t#*:}" "http://127.0.0.1:$PORT" > "$O/$w-$mode-${t%%:*}.txt" 2>&1; r=$?; echo "$w $mode ${t%%:*} rc=$r" | tee -a "$O/exit_codes.txt"; tail -3 "$O/$w-$mode-${t%%:*}.txt" | sed 's/^/   /'
    done
  else echo "$w $mode server did not come up: $(tail -3 "$O/serve-$w-$mode.log")"; rc=1; fi
  kill -0 $SP 2>/dev/null || { echo "$w $mode server was not alive at the end"; rc=1; }
  kill $SP 2>/dev/null; wait $SP 2>/dev/null; sleep 2
done; done
guard || exit 3
"$PY" -I "$T/t59/t59_verdict.py" "$O" > "$O/verdict.txt" 2>&1 || rc=1
cat "$O/verdict.txt"; echo "rc=$rc $([ $rc = 0 ] && echo T59_PASS || echo T59_FAIL)"; echo T59_DONE; exit $rc
