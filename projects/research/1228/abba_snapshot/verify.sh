set -eu
umask 077
cd "$HOME/inkling-lab-v3"
P="$HOME/qwen4-prod"; S=openclaw-qwen38-next.service; TAG=p1fix_20261226_0123; Q="$PWD/runs/q4/$TAG"
A=eca7f6b879f4974ab5bdd0d49b3094cad23887d6e29634693f513d3d4506d79b
PREV="$Q"; TAG=p23fix_20261226_1015; Q="$PWD/runs/q4/$TAG"; LAB="$PWD"; B0=457c46a712c5e37b6fed9ad861f0bd6f93161dd3c0a21e1689c81f744cc62b3e
LAST="$Q"; TAG=q4_abba_20261227_0226; Q="$LAB/runs/q4/$TAG"; B1=25f8331190ef4b876153d258d449d056d4958c676f98e56f3bd7542fa3fc1bf7
test "$(cat runs/q4/.gpu-maintenance/owner)" = "$TAG"
test "$(systemctl is-active "$S" || true)" = inactive
( cd "$P"; sha256sum --quiet -c "$Q/original.sha256" )
test "$(sha256sum "$Q/baseline" | cut -c1-64)" = "$B0"
test "$(sha256sum "$Q/current" | cut -c1-64)" = "$B1"
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
cd "$LAB"
set -o pipefail
R0="$LAB/runs/q4/gov/${TAG}_base"
R="$LAB/runs/q4/gov/${TAG}_cand"
H="$LAB/runs/q4/gov/${TAG}_http"
D="$Q/replay"
D2="$HOME/taskbench/runs/$TAG"
SET="$HOME/taskbench/runs/replay/set_v1.jsonl"
function idle() {
  test "$(cat "$LAB/runs/q4/.gpu-maintenance/owner")" = "$TAG"
  test "$(systemctl is-active "$S" || true)" = inactive
  (cd "$P"; sha256sum --quiet -c "$Q/original.sha256")
  test -z "$(ss -Hlt '( sport = :18344 or sport = :18355 )')"
  test -z "$(nvidia-smi --query-compute-apps=pid --format=csv,noheader)"
  test "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)" -lt 1024
  if test -e "$Q/binary.sha256"; then test "$(sha256sum "$Q/candidate" |cut -d' ' -f1)" = "$(cat "$Q/binary.sha256")"; fi
  guard > "$Q/guard-$1.log" 2>&1
}
stamp(){ echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/verify.status"; }
trap 'stamp "exit=$?"' EXIT

cd "$LAB"
grep -q live_complete "$Q/live.status"
tail -1 "$Q/live.status"|grep -q 'exit=0$'
idle red
test ! -e "$Q/red.log"
stamp red_before_change
bash "$Q/red.sh"
stamp observed_two_failures
(cd "$Q/incoming" && tar cf - crates/api/src/qwen4engine/turns.rs crates/api/src/qwen4engine/tests.rs docs/serving/openai_compatible_server.md) | tar xf - -C "$Q/src"
R6="$Q/c1"
mkdir "$R6"
(
 source "$Q/build_env.sh"
 trap 'guard > "$R6/opening.after" || exit 3' EXIT
 guard > "$R6/opening.before" || exit 3
 cargo fmt --all
 cargo test --release --locked --offline -j 14 -p astral-api --lib -- qwen4engine::turns::opening_ > "$R6/opening.log" 2>&1
 grep -q 'test result: ok. 3 passed' "$R6/opening.log"
)
stamp three_pass
bash "$LAST/r6/go.sh" "$Q" "$R6" > "$R6/run.log" 2>&1
cp "$R6/bin" "$Q/candidate"; cp "$R6/bin.sha" "$Q/binary.sha256"
(cd "$Q/src"; sha256sum crates/api/src/qwen4engine/turns.rs crates/api/src/qwen4engine/tests.rs docs/serving/openai_compatible_server.md > "$Q/c1.sha256")
stamp test_build_ok
idle after_build
timeout 1800 "$Q/candidate" selftest > "$Q/selftest.log" 2>&1
idle mx
ASTRAL_SELFTEST_ONLY=mxfp4 ASTRAL_MX_VIA_NVFP4=1 timeout 240 "$Q/candidate" selftest > "$Q/mx.log" 2>&1
idle after_mx
stamp gpu_check_complete
export Q
M="$LAB/runs/q4/gov/${TAG}_mix"
test ! -e "$M"
stamp candidate_mix
bash "$Q/diagnose.sh" "${TAG}_mix" "A1|$Q/baseline|ASTRAL_IGNORE_EOS=1|mix" "C1|$Q/candidate|ASTRAL_IGNORE_EOS=1|mix" "C2|$Q/candidate|ASTRAL_IGNORE_EOS=1|mix" "A2|$Q/baseline|ASTRAL_IGNORE_EOS=1|mix" > "$Q/mix.out" 2>&1
test "$(grep -c 'mix rc=0 .*MIX_OK' "$M/STATUS")" = 4
test "$(grep -c 'panic lines 0; error lines 0' "$M/STATUS")" = 4
idle after_mix
python3 -IB "$Q/publish/mix_summary.py" "$M" > "$Q/publish/candidate-mix.txt"
stamp candidate_mix_complete
cd "$LAB"
stamp long_mix
mkdir "$Q/long"
sed 's/"interactive",96,39/"interactive",512,39/' "$Q/probes.py" > "$Q/long/probes.py"
grep -q '"interactive",512,39' "$Q/long/probes.py"
L="$LAB/runs/q4/gov/${TAG}_long"
test ! -e "$L"
(
  tour="$Q"; export Q="$tour/long"
  bash "$tour/diagnose.sh" "${TAG}_long" "B1|$tour/current|ASTRAL_IGNORE_EOS=1|mix" "C1|$tour/candidate|ASTRAL_IGNORE_EOS=1|mix" "C2|$tour/candidate|ASTRAL_IGNORE_EOS=1|mix" "B2|$tour/current|ASTRAL_IGNORE_EOS=1|mix" > "$tour/long.out" 2>&1
)
test "$(grep -c 'mix rc=0 .*MIX_OK' "$L/STATUS")" = 4
test "$(grep -c 'panic lines 0; error lines 0' "$L/STATUS")" = 4
idle after_long
python3 -IB "$Q/publish/mix_summary.py" "$L" > "$Q/publish/long-mix.txt"
stamp long_mix_complete
