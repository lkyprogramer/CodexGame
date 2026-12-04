#!/usr/bin/env bash
# K22-A step 2a, step 1b (k22a2_s1b_contract.json), committed before it runs: step 1 failed on one rule only (at 8192 the i8 arm
# flipped 2 positions at margin 0.5, kv8 and the noise reference 1 each, over 1023 positions). Step 1b repeats step 1's T44 KL
# check with the same candidate on fresh windows of the same corpus (none of them step 1's document): 8 windows of 8192 and 3
# of 130944, every arm with CAND: f16 (reference), kv8 (ASTRAL_KV8=1, K22-N3L's kernel), kv8h (ASTRAL_KV8=1 ASTRAL_ATTN_QK=i8)
# and f16t1k (ASTRAL_TMAX=1024, the noise reference); serving path, batched prefill to L - 1024, then decode, the last 1023
# positions scored against f16 by t25_kld.py; its per-position arrays go to pos<L>-<offset>.json; verdict by a2_s1b_sum.py over
# the pooled positions of each length. Every arm starts without ASTRAL_F16ACC, ASTRAL_ATTN_F16ACC, ASTRAL_ATTN_QK, ASTRAL_KV8
# and ASTRAL_TMAX.
# usage: a2_s1b.sh CAND
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
CAND=${1:?candidate executable}
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; PY="$LAB/venv/bin/python"; IDS="$LAB/runs/t17/inputs/ids.json"
O="$LAB/runs/k22/a2s1b_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" && echo "$O" > "$LAB/runs/k22/LATEST_A2S1B" || exit 1
echo "$O"
[ -x "$CAND" ] || { echo "missing executable" >&2; exit 1; }
guard > "$O/guard_before.txt" 2>&1 || exit 3
W8="38000 76000 114000 152000 190000 228000 266000 302000"; W130="30000 100000 179000"
{ sha256sum "$CAND" "$A1" "$TOOLS/a2_s1b.sh" "$TOOLS/a2_s1b_sum.py" "$TOOLS/k22a2_s1b_contract.json" "$LAB/pkg/tools/t25/t25_kld.py" "$IDS"; echo "w8 $W8 w130 $W130"; date -u +%FT%TZ; } > "$O/identity.txt"
U=(env -u ASTRAL_F16ACC -u ASTRAL_ATTN_F16ACC -u ASTRAL_ATTN_QK -u ASTRAL_KV8 -u ASTRAL_TMAX)
: > "$O/rc.txt"
for L in 8192 130944; do
  W=$W8; [ $L = 130944 ] && W=$W130
  for off in $W; do
    t="$L-$off"
    "$PY" -I - "$IDS" "$off" "$L" "$O/base$t.bin" <<'E'
import json, struct, sys
o, n = int(sys.argv[2]), int(sys.argv[3])
ids = json.load(open(sys.argv[1]))[o:o + n]
if len(ids) != n:
    sys.exit("window past the end of the corpus")
with open(sys.argv[4], "wb") as f:
    f.write(b"_logits_" + struct.pack("<iii", len(ids), 200058, 1) + struct.pack("<%dI" % len(ids), *ids))
E
    echo "$t base rc=$?" >> "$O/rc.txt"
    for m in f16 kv8 kv8h f16t1k; do
      e=(X=1); [ $m = kv8 ] && e=(ASTRAL_KV8=1); [ $m = kv8h ] && e=(ASTRAL_KV8=1 ASTRAL_ATTN_QK=i8); [ $m = f16t1k ] && e=(ASTRAL_TMAX=1024)
      "${U[@]}" "${e[@]}" ASTRAL_DUMP_FIRST=$((L - 1024)) ASTRAL_DUMP_PREFILL=1 timeout 1800 "$CAND" dump-logits "$A1" "$O/base$t.bin" "$O/$m$t.bin" > "$O/kl_$m$t.log" 2>&1
      echo "$t $m rc=$?" >> "$O/rc.txt"
    done
    "$PY" -I "$LAB/pkg/tools/t25/t25_kld.py" "$O/kl$t.json" "bin:$O/f16$t.bin=bin:$O/kv8$t.bin" "bin:$O/f16$t.bin=bin:$O/kv8h$t.bin" "bin:$O/f16$t.bin=bin:$O/f16t1k$t.bin" > "$O/kl$t.txt" 2>&1
    echo "$t kld rc=$?" >> "$O/rc.txt"
    "$PY" -I - "$O/kl$t.json" "$O/pos$t.json" <<'E'
import json, sys
import numpy as np
z = [np.load("%s.%d.npz" % (sys.argv[1], i)) for i in range(3)]
for q in z[1:]:
    if not (np.array_equal(q["pos"], z[0]["pos"]) and np.array_equal(q["ref_arg"], z[0]["ref_arg"])):
        sys.exit("pairs disagree on positions or the reference argmax")
json.dump({"pos": [int(x) for x in z[0]["pos"]], "ref_margin": [round(float(x), 5) for x in z[0]["ref_margin"]],
           "kl": [[float("%.6g" % x) for x in q["kl"]] for q in z], "agree": [[int(bool(x)) for x in q["agree"]] for q in z]},
          open(sys.argv[2], "w"))
E
    echo "$t pos rc=$?" >> "$O/rc.txt"
    ( cd "$O" && sha256sum *"$t".bin >> kl_bins.sha256 ); rm -f "$O"/*"$t".bin
  done
done
guard > "$O/guard_after.txt" 2>&1 || exit 3
"$PY" -I "$TOOLS/a2_s1b_sum.py" "$O" > "$O/report.txt" 2>&1; r=$?
cat "$O/report.txt"
echo DONE >> "$O/STATUS"
exit $r
