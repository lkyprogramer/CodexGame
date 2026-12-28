#!/usr/bin/env bash
# Run with the GPU window lock. All mutations are in private, disposable copies.
set -euo pipefail
export Q
cd "$LAB"
idle trace_begin
stamp trace_start
python3 -IB "$Q/publish/mix_probe.py" "$LAST/publish/http_probes.py" "$Q/probes.py"
cp "$LAST/diagnose.sh" "$Q/diagnose.sh"
for version in current control; do
  TD="$Q/trace-$version"
  test ! -e "$TD"
  cp -R "$Q/src" "$TD"
  (cd "$TD"; sha256sum --quiet -c "$LAST/changed.sha256")
  python3 -IB "$Q/publish/trace.py" "$TD" "$version"
  (
    source "$Q/build_env.sh"
    cd "$TD"
    guard > "$Q/pre-$version.guard" || exit 3
    trap 'guard > "$Q/post-$version.guard" || exit 3' EXIT
    cargo build --locked --release --offline -j 14 -p astral-cli > "$Q/$version.build" 2>&1
    cp "$CARGO_TARGET_DIR/release/astral" "$Q/$version.bin"
  )
  stamp "built $version"
done
cd "$Q"; sha256sum current.bin control.bin >> publish/inputs.txt
cd "$LAB"
idle trace_mix
EXP="${TAG}_diag"
M="$LAB/runs/q4/gov/$EXP"
test ! -e "$M"
bash "$Q/diagnose.sh" "$EXP" "A1|$Q/baseline|ASTRAL_IGNORE_EOS=1|mix" "B1|$Q/current|ASTRAL_IGNORE_EOS=1|mix" "T1|$Q/current.bin|ASTRAL_IGNORE_EOS=1|mix" "X1|$Q/control.bin|ASTRAL_IGNORE_EOS=1|mix" "X2|$Q/control.bin|ASTRAL_IGNORE_EOS=1|mix" "T2|$Q/current.bin|ASTRAL_IGNORE_EOS=1|mix" "B2|$Q/current|ASTRAL_IGNORE_EOS=1|mix" "A2|$Q/baseline|ASTRAL_IGNORE_EOS=1|mix" > "$Q/trace.out" 2>&1
test "$(grep -c 'mix rc=0 .*MIX_OK' "$M/STATUS")" = 8
test "$(grep -c 'panic lines 0; error lines 0' "$M/STATUS")" = 8
idle trace_done
stamp trace_complete
