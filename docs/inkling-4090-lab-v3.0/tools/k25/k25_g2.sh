#!/usr/bin/env bash
# K25 step 2 (written before the run): G2 on the default-on candidate. The candidate binary ($LAB/scratch/k25, fork k25-items1,
# ASTRAL_NVFP4_ITEMS1 on unless =0) replaces $LAB/src/astral/target/release/astral for the run (t16_g2.sh reads that path); the
# previous binary is kept as astral.pre-k25-<sha8> and put back afterwards whatever the outcome.
# Gate: t16_g2.sh exit 0 (its g2_judge verdict); guard before and after (exit 3 = stop and notify).
# Reported, not gated: how many logs of this G2 hold the marker "K25 nvfp4 items1 path taken".
# usage: k25_g2.sh <package dir on the 4090>
set -u
source "$HOME/inkling-lab-v3/env.sh"
PK=${1:?package dir}
CAND="$LAB/scratch/k25/target/release/astral"; SH="$LAB/src/astral/target/release/astral"
O="$LAB/runs/k25/g2_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O"; echo "$O" > "$LAB/runs/k25/LATEST_G2"
guard > "$O/guard_before.txt" 2>&1 || { echo "guard rc=3" > "$O/status.txt"; exit 3; }
OLD=$(sha256sum "$SH" | cut -c1-8); BAK="$LAB/src/astral/target/release/astral.pre-k25-$OLD"
[ -e "$BAK" ] || cp -p "$SH" "$BAK" || exit 1
{ sha256sum "$CAND" "$SH" "$BAK" "$0" "$PK/tools/t16/t16_g2.sh"; git -C "$LAB/scratch/k25" log --oneline -1; date -u +%FT%TZ; } > "$O/identity.txt"
cp -p "$CAND" "$SH" || exit 1
SINCE=$(date +%s)
bash "$PK/tools/t16/t16_g2.sh" > "$O/g2.log" 2>&1; rc=$?
cp -p "$BAK" "$SH"; echo "restored $(sha256sum "$SH" | cut -c1-8) (was $OLD)" >> "$O/status.txt"
n=$(find "$LAB/runs" -newermt "@$SINCE" -type f \( -name '*.log' -o -name '*.txt' -o -name '*.err' \) -size -50M -print0 2>/dev/null | xargs -0 grep -l "K25 nvfp4 items1 path taken" 2>/dev/null | wc -l)
echo "marker files=$n" >> "$O/status.txt"
guard > "$O/guard_after.txt" 2>&1 || { echo "guard_after rc=3" >> "$O/status.txt"; exit 3; }
echo "g2 rc=$rc" >> "$O/status.txt"; echo DONE >> "$O/status.txt"; exit $rc
