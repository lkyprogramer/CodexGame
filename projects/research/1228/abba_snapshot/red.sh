set -eu
umask 077
cd "$HOME/inkling-lab-v3"
P="$HOME/qwen4-prod"; S=openclaw-qwen38-next.service; TAG=p1fix_20261226_0123; Q="$PWD/runs/q4/$TAG"
A=eca7f6b879f4974ab5bdd0d49b3094cad23887d6e29634693f513d3d4506d79b
PREV="$Q"; TAG=p23fix_20261226_1015; Q="$PWD/runs/q4/$TAG"; LAB="$PWD"; B0=457c46a712c5e37b6fed9ad861f0bd6f93161dd3c0a21e1689c81f744cc62b3e
LAST="$Q"; TAG=q4_abba_20261227_0226; Q="$LAB/runs/q4/$TAG"; B1=25f8331190ef4b876153d258d449d056d4958c676f98e56f3bd7542fa3fc1bf7
set -euo pipefail
source "$Q/build_env.sh"
guard > "$Q/red.guard" || exit 3
trap 'guard > "$Q/red.after" || exit 3' EXIT
set +e
cargo test --release --locked --offline -j 14 -p astral-api --lib -- qwen4engine::turns::opening_ > "$Q/red.log" 2>&1
code=$?
set -e
test "$code" = 101
grep -q 'test result: FAILED. 0 passed; 2 failed' "$Q/red.log"
echo REGRESSION_REPRODUCED
