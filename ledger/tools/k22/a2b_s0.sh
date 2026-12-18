#!/usr/bin/env bash
# K22-A step 2b, step 0 (k22a2b_s0_contract.json), committed before it runs: the FP8 P V forms of the trace probe
# (ASTRAL_TRACE_PV=1, fork k22b-pvsim) at the last position of prefixes of the T17 token stream, f16 K/V (no ASTRAL_KV8;
# f16 holds up to 132,096). One manifest line per length in A2B_LENGTHS (default "32768 65536 130944"): batched prefill
# to L - 1 (ASTRAL_TRACE_PREFILL=1), then the probed step. Verdict by a2b_s0_sum.py.
# usage: a2b_s0.sh PROBE_BINARY
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
EXE=${1:?probe binary}
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; PY="$LAB/venv/bin/python"
O="$LAB/runs/k22/a2bs0_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" && echo "$O" > "$LAB/runs/k22/LATEST_A2BS0" || exit 1
echo "$O"
[ -x "$EXE" ] || { echo "missing $EXE" >&2; exit 1; }
guard > "$O/guard_before.txt" 2>&1 || exit 3
LENS=${A2B_LENGTHS:-32768 65536 130944}
{ sha256sum "$EXE" "$A1" "$TOOLS/a2b_s0.sh" "$TOOLS/a2b_s0_sum.py" "$TOOLS/k22a2b_s0_contract.json" "$LAB/runs/t17/inputs/ids.json"; echo "lengths $LENS"; date -u +%FT%TZ; } > "$O/identity.txt"
"$PY" -I - "$LAB/runs/t17/inputs/ids.json" "$O/m.tsv" $LENS <<'E'
import json, sys
ids = json.load(open(sys.argv[1]))
with open(sys.argv[2], "w") as f:
    for L in map(int, sys.argv[3:]):
        f.write("q%d\t%d\t%s\n" % (L, L, " ".join(map(str, ids[:L]))))
E
env -u ASTRAL_F16ACC -u ASTRAL_ATTN_F16ACC -u ASTRAL_ATTN_QK -u ASTRAL_KV8 -u ASTRAL_TMAX -u ASTRAL_TRACE_QK ASTRAL_TRACE_PREFILL=1 ASTRAL_TRACE_PV=1 timeout 5400 "$EXE" trace "$A1" "$O/m.tsv" "$O/trace" > "$O/trace.log" 2>&1
echo "trace rc=$?" | tee "$O/rc.txt"
guard > "$O/guard_after.txt" 2>&1 || exit 3
rm -f "$O"/trace/*.trace.f32
gzip -k "$O/trace/trace.jsonl"
"$PY" -I "$TOOLS/a2b_s0_sum.py" "$O" > "$O/report.txt" 2>&1; r=$?
cat "$O/report.txt"
echo DONE >> "$O/STATUS"
exit $r
