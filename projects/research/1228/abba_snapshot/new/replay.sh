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
stamp(){ echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/fixed.status"; }
trap 'stamp "exit=$?"' EXIT

idle replay
stamp replay
test ! -e "$D"
bash scratch/taskbench/tb_replay.sh "$D" "$SET" "A|$Q/baseline|-|" "B|$Q/candidate|-|" "B|$Q/candidate|-|" "A|$Q/baseline|-|" > "$Q/replay.log" 2>&1
idle replay_after
test "$(grep -c ' rc=0 ' "$D/STATUS")" = 4
! grep -q 'guard rc=3' "$D/STATUS" || exit 3
python3 -IB "$LAST/publish/replay_metrics.py" "$D" > "$Q/publish/de-fixed.json"
mkdir "$Q/fixed"
cp "$LAST/publish/"{aggregate_replay,recompute}.py "$Q/fixed/"
cd "$Q/fixed"
python3 -IB aggregate_replay.py "$D" "$SET" > times.json
python3 -IB recompute.py > "$Q/publish/de-ratios.txt"
python3 -IB - <<'PY'
import json,pathlib
d=json.loads(pathlib.Path('../publish/de-fixed.json').read_text())
a,b,c,e=[x["s"] for x in d.values()]
assert 0.99<=e/a<=1.01 and 0.99<=c/b<=1.01
assert all(x['cached_n']==776 and x['cache_changed_vs_A1']==0 for x in d.values())
PY
stamp replay_complete
