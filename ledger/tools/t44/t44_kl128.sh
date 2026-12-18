#!/usr/bin/env bash
# T44: KV8 against f16 on logits at 128K, where no llama.cpp reference fits. Astral serving path
# (dump-logits with ASTRAL_DUMP_PREFILL=1: batched prefill to FIRST, then decode steps) on the
# first L tokens of the T17 corpus, scoring the last 1023 positions (FIRST = L - 1024), three ways:
#   f16     capacity L + 1 <= 132096, the default;
#   kv8     ASTRAL_KV8=1;
#   f16t1k  f16 with ASTRAL_TMAX=1024 (prefill in 1024-token chunks instead of 2048): the same
#           precision with another batch shape, the noise reference for f16 = kv8.
# Also at L = 8192, to see whether the KV8 error grows with length. dump-logits reads only the
# header and token ids of its base file, so the base is written here without logits.
# t25_kld.py pairs per length: f16 = kv8, f16 = f16t1k.
# usage: t44_kl128.sh [lengths, default "8192 130944"]
set -u
source "$HOME/inkling-lab-v3/env.sh"
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"
AST="$LAB/src/astral/target/release/astral"; PY="$LAB/venv/bin/python"; I="$LAB/runs/t17/inputs"
O="$LAB/runs/t44/$(date -u +%Y%m%dT%H%M%SZ)-kl"; mkdir -p "$O"; echo "$O" > "$LAB/runs/t44/LATEST_KL"
guard || exit 3
sha256sum "$AST" "$I/ids.json" > "$O/identity.txt"
rc=0
for L in ${1:-8192 130944}; do   # no pipe: rc must survive the loop
  "$PY" -I - "$I/ids.json" "$L" "$O/base$L.bin" <<'EOF' || rc=1
import json, struct, sys
ids = json.load(open(sys.argv[1]))[:int(sys.argv[2])]
# llama.cpp KL-base header: n_ctx, n_vocab, n_chunk, then the ids. n_vocab is the length of Astral's
# logits, the tokenizer's 200058 (not the 201024 rows of the padded LM head).
with open(sys.argv[3], "wb") as f:
    f.write(b"_logits_" + struct.pack("<iii", len(ids), 200058, 1) + struct.pack("<%dI" % len(ids), *ids))
EOF
  for m in f16 kv8 f16t1k; do
    e=(X=1); [ $m = kv8 ] && e=(ASTRAL_KV8=1); [ $m = f16t1k ] && e=(ASTRAL_TMAX=1024)
    env "${e[@]}" ASTRAL_DUMP_FIRST=$((L - 1024)) ASTRAL_DUMP_PREFILL=1 "$AST" dump-logits "$A1" "$O/base$L.bin" "$O/$m$L.bin" > "$O/$m$L.log" 2>&1 || rc=1
  done
  "$PY" -I "$LAB/pkg/tools/t25/t25_kld.py" "$O/kl$L.json" "bin:$O/f16$L.bin=bin:$O/kv8$L.bin" "bin:$O/f16$L.bin=bin:$O/f16t1k$L.bin" > "$O/kl$L.txt" 2>&1 || rc=1
  { echo "== L $L (pair 0: f16 = kv8, pair 1: f16 = f16t1k)"; cat "$O/kl$L.txt"; } >> "$O/summary.txt"
  ( cd "$O" && sha256sum *"$L".bin >> bins.sha256 ); rm -f "$O"/*"$L".bin
done
guard || exit 3
echo "rc=$rc" >> "$O/summary.txt"; cat "$O/summary.txt"
exit $rc
