#!/usr/bin/env bash
# G2 on a candidate executable (generalises k25_g2.sh; written before the run). The candidate replaces
# $LAB/src/astral/target/release/astral for the run (t16_g2.sh reads that path); the previous binary is kept as
# astral.pre-<label>-<sha8> and put back afterwards whatever the outcome.
# Gate: t16_g2.sh exit 0 (its g2_judge verdict); guard before and after (exit 3 = stop and notify).
# usage: g2_candidate.sh CANDIDATE LABEL [CHECKOUT]    (CHECKOUT: git tree the candidate was built from, for identity)
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd) || exit 1
CAND=${1:?candidate executable}; LABEL=${2:?label}; TREE=${3:-}
SH="$LAB/src/astral/target/release/astral"
O="$LAB/runs/g2/${LABEL}_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" && echo "$O" > "$LAB/runs/g2/LATEST" || exit 1
echo "$O"
guard > "$O/guard_before.txt" 2>&1 || { echo "guard rc=3" > "$O/status.txt"; exit 3; }
OLD=$(sha256sum "$SH" | cut -c1-8); BAK="$LAB/src/astral/target/release/astral.pre-$LABEL-$OLD"
[ -e "$BAK" ] || cp -p "$SH" "$BAK" || exit 1
{ sha256sum "$CAND" "$SH" "$BAK" "$0" "$TOOLS/t16/t16_g2.sh"; [ -n "$TREE" ] && git -C "$TREE" log --oneline -1; date -u +%FT%TZ; } > "$O/identity.txt" 2>&1
cp -p "$CAND" "$SH" || exit 1
bash "$TOOLS/t16/t16_g2.sh" > "$O/g2.log" 2>&1; rc=$?
cp -p "$BAK" "$SH"; echo "restored $(sha256sum "$SH" | cut -c1-8) (was $OLD)" >> "$O/status.txt"
guard > "$O/guard_after.txt" 2>&1 || { echo "guard_after rc=3" >> "$O/status.txt"; exit 3; }
echo "g2 rc=$rc" >> "$O/status.txt"; echo DONE >> "$O/status.txt"; exit $rc
