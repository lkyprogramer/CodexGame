set -eu
umask 077
cd "$HOME/inkling-lab-v3"
P="$HOME/qwen4-prod"; S=openclaw-qwen38-next.service; TAG=p1fix_20261226_0123; Q="$PWD/runs/q4/$TAG"
A=eca7f6b879f4974ab5bdd0d49b3094cad23887d6e29634693f513d3d4506d79b
PREV="$Q"; TAG=p23fix_20261226_1015; Q="$PWD/runs/q4/$TAG"; LAB="$PWD"; B0=457c46a712c5e37b6fed9ad861f0bd6f93161dd3c0a21e1689c81f744cc62b3e
LAST="$Q"; TAG=q4_abba_20261227_0226; Q="$LAB/runs/q4/$TAG"; B1=25f8331190ef4b876153d258d449d056d4958c676f98e56f3bd7542fa3fc1bf7
test "$(cat runs/q4/.gpu-maintenance/owner)" = "$TAG"
test "$(systemctl is-active "$S" || true)" = inactive
test -z "$(nvidia-smi --query-compute-apps=pid --format=csv,noheader)"
test -z "$(ss -Hlt '( sport = :18344 or sport = :18355 )')"
N="$Q/new"; CORE="$Q"
cd "$N"
test ! -e baseline; cd "$N/src"
test "$(sha256sum Cargo.lock|cut -c1-64)" = e89138073b7497e542603cf279fcfea82597ca5edd8af5929c61251df55bb3fe
Q="$N"; source "$N/build_env.sh"
set -o pipefail
stamp(){ echo "$(date -u +%FT%TZ) $*" |tee -a "$Q/build.status"; }
trap 'rc=$?; guard > "$Q/build_guard.after" || exit 3; stamp "exit=$rc"' EXIT
guard > "$Q/build_guard.before" || exit 3
stamp baseline_37de801
cargo build --locked --offline --release -j 14 -p astral-cli > "$N/base.build" 2>&1
guard > "$Q/base.after" || exit 3
cp "$CARGO_TARGET_DIR/release/astral" "$Q/baseline"
(cd "$Q"; sha256sum baseline|cut -c1-64 > baseline.sha)
stamp baseline_built
(cd "$N/incoming"; tar cf - crates/api/src/qwen4engine/turns.rs crates/api/src/qwen4engine/tests.rs docs/serving/openai_compatible_server.md)|tar xf - -C "$N/src"
mkdir "$Q/e1"
stamp regression
cargo fmt --all
cargo test --locked --offline --release -j 14 -p astral-api --lib -- qwen4engine::turns::opening_ > "$Q/e1/opening.log" 2>&1
guard > "$Q/e1/opening.after" || exit 3
grep -q 'test result: ok. 3 passed' "$Q/e1/opening.log"
stamp workspace
bash "$LAST/r6/go.sh" "$Q" "$Q/e1" > "$Q/e1/run.log" 2>&1
cp "$Q/e1/bin" "$Q/candidate"
cp "$Q/e1/bin.sha" "$Q/binary.sha256"
(cd "$Q/src"; sha256sum crates/api/src/qwen4engine/turns.rs crates/api/src/qwen4engine/tests.rs docs/serving/openai_compatible_server.md > "$Q/changed.sha256")
cd "$Q"
sha256sum baseline candidate src/Cargo.lock > publish/inputs.txt
cat changed.sha256 >> publish/inputs.txt
stamp integration_built

