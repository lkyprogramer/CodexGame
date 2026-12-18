#!/usr/bin/env bash
# num-4L on set E (t25_e.sh with rule_num4l.json and its negative controls) for a candidate executable, written before its
# first run (v3.0.122, K22-N1 step 1). The candidate replaces $LAB/src/astral/target/release/astral for the run (t25_e.sh
# and t25_run.sh read that path); the previous binary is kept as astral.pre-<label>-<sha8> and put back afterwards whatever
# the outcome (as g2_candidate.sh). The caller's environment (e.g. ASTRAL_MMA_INT8=1) reaches every Astral process of the
# run, the negative controls included. Exit: t25_e.sh's (0 PASS); a judge INVALID (t25_judge.py exit 3) is returned as 4
# so that 3 keeps meaning the driver guard (stop and notify).
# usage: t25e_candidate.sh CANDIDATE LABEL
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd) || exit 1
CAND=${1:?candidate executable}; LABEL=${2:?label}
SH="$LAB/src/astral/target/release/astral"; T="$LAB/pkg/tools/t25"
O="$LAB/runs/t25/cand_${LABEL}_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" || exit 1
echo "$O"
guard > "$O/guard_before.txt" 2>&1 || { echo "guard rc=3" > "$O/status.txt"; exit 3; }
OLD=$(sha256sum "$SH" | cut -c1-8); BAK="$LAB/src/astral/target/release/astral.pre-$LABEL-$OLD"
[ -e "$BAK" ] || cp -p "$SH" "$BAK" || exit 1
{ sha256sum "$CAND" "$SH" "$BAK" "$0" "$TOOLS/t25/t25_e.sh" "$T/t25_run.sh" "$T/t25_judge.py" "$T/rule_num4l.json" "$T/negs_expect.json"; env | grep '^ASTRAL_' | sort; date -u +%FT%TZ; } > "$O/identity.txt" 2>&1
cp -p "$CAND" "$SH" || exit 1
bash "$TOOLS/t25/t25_e.sh" > "$O/t25_e.log" 2>&1; rc=$?
cp -p "$BAK" "$SH"; echo "restored $(sha256sum "$SH" | cut -c1-8) (was $OLD)" >> "$O/status.txt"
R=$(cat "$LAB/runs/t25/LATEST_e"); echo "run $R" >> "$O/status.txt"
[ $rc = 3 ] && grep -q '^judge rc=3' "$R/STATUS" 2> /dev/null && rc=4
guard > "$O/guard_after.txt" 2>&1 || { echo "guard_after rc=3" >> "$O/status.txt"; exit 3; }
echo "t25_e rc=$rc" >> "$O/status.txt"; echo DONE >> "$O/status.txt"; exit $rc
