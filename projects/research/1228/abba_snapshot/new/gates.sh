set -eu
umask 077
cd "$HOME/inkling-lab-v3"
P="$HOME/qwen4-prod"; S=openclaw-qwen38-next.service; TAG=p1fix_20261226_0123; Q="$PWD/runs/q4/$TAG"
A=eca7f6b879f4974ab5bdd0d49b3094cad23887d6e29634693f513d3d4506d79b
PREV="$Q"; TAG=p23fix_20261226_1015; Q="$PWD/runs/q4/$TAG"; LAB="$PWD"; B0=457c46a712c5e37b6fed9ad861f0bd6f93161dd3c0a21e1689c81f744cc62b3e
LAST="$Q"; TAG=q4_abba_20261227_0226; Q="$LAB/runs/q4/$TAG"; B1=25f8331190ef4b876153d258d449d056d4958c676f98e56f3bd7542fa3fc1bf7
OWNER="$TAG"; CORE="$Q"; Q="$Q/new"; TAG="${TAG}_int"; B0="$(cat "$Q/baseline.sha")"
test "$(cat runs/q4/.gpu-maintenance/owner)" = "$OWNER"
test "$(systemctl is-active "$S" || true)" = inactive
( cd "$P"; sha256sum --quiet -c "$Q/original.sha256" )
test "$(sha256sum "$Q/baseline" | cut -c1-64)" = "$B0"
test "$(sha256sum "$Q/candidate" | cut -c1-64)" = "$(cat "$Q/binary.sha256")"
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
  test "$(cat "$LAB/runs/q4/.gpu-maintenance/owner")" = "$OWNER"
  test "$(systemctl is-active "$S" || true)" = inactive
  (cd "$P"; sha256sum --quiet -c "$Q/original.sha256")
  test -z "$(ss -Hlt '( sport = :18344 or sport = :18355 )')"
  test -z "$(nvidia-smi --query-compute-apps=pid --format=csv,noheader)"
  test "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)" -lt 1024
  if test -e "$Q/binary.sha256"; then test "$(sha256sum "$Q/candidate" |cut -d' ' -f1)" = "$(cat "$Q/binary.sha256")"; fi
  guard > "$Q/guard-$1.log" 2>&1
}
stamp(){ echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/gates.status"; }
trap 'stamp "exit=$?"' EXIT

export Q
grep -q integration_built "$Q/build.status"
idle integrated
stamp gpu
timeout 1800 "$Q/candidate" selftest > "$Q/selftest.log" 2>&1
idle gpu_mx
ASTRAL_SELFTEST_ONLY=mxfp4 ASTRAL_MX_VIA_NVFP4=1 timeout 240 "$Q/candidate" selftest > "$Q/mx.log" 2>&1
idle gpu_done
stamp gpu_done
test ! -e "$R0"; test ! -e "$R"; test ! -e "$H"
stamp clients
bash scratch/gov/gate.sh "${TAG}_base" "A|$Q/baseline||ref,par4,check,pi" > "$Q/base.out" 2>&1
idle candidate
cp "$LAST/publish/strict.py" "$Q/"
bash "$LAST/gate2.sh" "${TAG}_cand" "B|$Q/candidate||ref,par4,check,pi" > "$Q/candidate.out" 2>&1
for folder in "$R0" "$R";do
 test "$(grep -c ' rc=0 ' "$folder/STATUS")" = 4
 test "$(grep -cF 'requests 30, not finished []' "$folder/STATUS")" = 2
 grep -q 'panic lines 0; error lines 0' "$folder/STATUS"
done
grep -q 'STRICT_OK' "$Q/strict2.log"
python3 -IB scratch/kv2/turns.py same "$R/B_ref.jsonl" "$R0/A_ref.jsonl" > "$Q/ref.same"
python3 -IB scratch/v2/q4_v2_487_replay.py same "$R0/A_pi.jsonl" "$R/B_pi.jsonl" > "$Q/pi.same"
grep -q 'same deltas 102' "$Q/pi.same"
grep -qF "PASS requests 30, different from alone []" "$Q/ref.same"
stamp http
idle http
RUNSH="$P/run.sh" bash scratch/gov/http.sh "${TAG}_http" "$Q/candidate" "$P/draft/dflash2-ft-d2f2892f" > "$Q/http.out" 2>&1
grep -q 'http gate rc=0' "$H/WRAP.txt"
test -s "$H/http_sum.txt"
! grep -q 'FAIL' "$H/http_sum.txt" || exit 2
idle mix
stamp mix
M="$LAB/runs/q4/gov/${TAG}_mix"
test ! -e "$M"
cp "$CORE/diagnose.sh" "$Q/diagnose.sh"
cp "$CORE/probes.py" "$Q/probes.py"
bash "$Q/diagnose.sh" "${TAG}_mix" "D1|$Q/baseline|ASTRAL_IGNORE_EOS=1|mix" "E1|$Q/candidate|ASTRAL_IGNORE_EOS=1|mix" "E2|$Q/candidate|ASTRAL_IGNORE_EOS=1|mix" "D2|$Q/baseline|ASTRAL_IGNORE_EOS=1|mix" > "$Q/mix.out" 2>&1
test "$(grep -c 'mix rc=0 .*MIX_OK' "$M/STATUS")" = 4
test "$(grep -c 'panic lines 0; error lines 0' "$M/STATUS")" = 4
idle after_mix
python3 -IB "$CORE/publish/mix_summary.py" "$M" > "$Q/publish/mix.txt"
stamp mix_complete
cd "$LAB"
stamp long_mix
mkdir "$Q/long"
sed 's/"interactive",96,39/"interactive",512,39/' "$Q/probes.py" > "$Q/long/probes.py"
grep -q '"interactive",512,39' "$Q/long/probes.py"
L="$LAB/runs/q4/gov/${TAG}_long"
test ! -e "$L"
(
  tour="$Q"; export Q="$tour/long"
  bash "$tour/diagnose.sh" "${TAG}_long" "D1|$tour/baseline|ASTRAL_IGNORE_EOS=1|mix" "E1|$tour/candidate|ASTRAL_IGNORE_EOS=1|mix" "E2|$tour/candidate|ASTRAL_IGNORE_EOS=1|mix" "D2|$tour/baseline|ASTRAL_IGNORE_EOS=1|mix" > "$tour/long.out" 2>&1
)
test "$(grep -c 'mix rc=0 .*MIX_OK' "$L/STATUS")" = 4
test "$(grep -c 'panic lines 0; error lines 0' "$L/STATUS")" = 4
idle after_long
python3 -IB "$CORE/publish/mix_summary.py" "$L" > "$Q/publish/long-mix.txt"
stamp long_mix_complete
idle quality
QQ="$LAB/runs/q4/gov/${TAG}_quality"
test ! -e "$QQ"
stamp quality
bash scratch/gov/gate.sh "${TAG}_quality" "A1|$Q/baseline||eval" "B1|$Q/candidate||eval" "B2|$Q/candidate||eval" "A2|$Q/baseline||eval" > "$Q/quality.out" 2>&1
test "$(grep -c ' eval rc=0 ' "$QQ/STATUS")" = 4
test "$(grep -c 'items 208 .* error 0 ' "$QQ/STATUS")" = 4
test "$(grep -c 'panic lines 0; error lines 0' "$QQ/STATUS")" = 4
idle quality_end
python3 -IB "$LAST/publish/quality_score.py" "$QQ" > "$Q/publish/quality.json"
stamp quality_complete

