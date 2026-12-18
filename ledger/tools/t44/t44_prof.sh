#!/usr/bin/env bash
# T44 / K18: where decode time goes at long context after T45 and KV8. nsys CUDA trace with graph
# nodes (as T42), plain decode of 64 tokens after a T17-corpus prompt: 130944 tokens with f16 and
# with ASTRAL_KV8=1, 204800 tokens (KV8, capacity 205824). t16_kernels.py: per-step busy, span and
# the kernel table. usage: t44_prof.sh [binary] [cases, default "130944:f16 130944:kv8 204800:kv8";
# a case is L:f16|kv8[:VAR=value,...] with extra environment, e.g. 130944:kv8:ASTRAL_K18=gk8]
set -u
source "$HOME/inkling-lab-v3/env.sh"
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; AST=${1:-$LAB/src/astral/target/release/astral}; PY="$LAB/venv/bin/python"
O="$LAB/runs/t44/$(date -u +%Y%m%dT%H%M%SZ)-prof"; mkdir -p "$O"; echo "$O" > "$LAB/runs/t44/LATEST_PROF"
guard || exit 3
{ git -C "$LAB/src/astral" rev-parse HEAD; git -C "$LAB/src/astral" status --short; sha256sum "$AST"; nsys --version; } > "$O/identity.txt"
ids() { "$PY" -I -c "import json,sys; print(' '.join(map(str, json.load(open(sys.argv[1]))[:int(sys.argv[2])])))" "$LAB/runs/t17/inputs/ids.json" "$1"; }
NS=(nsys profile --trace=cuda --cuda-graph-trace=node --sample=none --cpuctxsw=none -f true)
rc=0
for c in ${2:-130944:f16 130944:kv8 204800:kv8}; do
  L=${c%%:*}; rest=${c#*:}; m=${rest%%:*}; x=""; [ "$rest" != "$m" ] && x=${rest#*:}
  e=(X=1); [ $m = kv8 ] && e=(ASTRAL_KV8=1)
  [ -n "$x" ] && { IFS=, read -ra xe <<< "$x"; e+=("${xe[@]}"); m=$m-${x//[^A-Za-z0-9]/}; }
  [ -f "$O/p$L.ids" ] || ids $L > "$O/p$L.ids"   # @file: a 200K-token prompt exceeds ARG_MAX
  env "${e[@]}" ASTRAL_CTX=$((L + 1024)) "${NS[@]}" -o "$O/dec$L$m" "$AST" generate "$A1" 64 "@$O/p$L.ids" > "$O/dec$L$m.log" 2>&1 || rc=1
  nsys export --type sqlite -o "$O/dec$L$m.sqlite" -f true "$O/dec$L$m.nsys-rep" > /dev/null 2>&1
  "$PY" -I "$LAB/pkg/tools/t16/t16_kernels.py" "$O/dec$L$m.sqlite" > "$O/dec$L$m.kernels.txt" || rc=1
  echo "== $L $m: $(grep -E "^prompt .* tok/s" "$O/dec$L$m.log")"; head -14 "$O/dec$L$m.kernels.txt"
done | tee "$O/summary.txt"
rm -f "$O"/*.sqlite
guard || exit 3
exit $rc
