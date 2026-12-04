#!/usr/bin/env bash
# 4090 lab cleanup of 2026-12-04 (v3.0.157); keep list is that day's. See docs/08_runbooks.md section 10.
# usage: cleanup.sh dry|run
set -u
MODE=${1:-dry}
cd ~/inkling-lab-v3 || exit 1
KEEP_RUNS="runs/t20/20261204T035826Z runs/w2/20261204T031042Z runs/t19/20261204T033112Z-c runs/t20/20261203T164639Z runs/t20/20261203T145656Z runs/t20/20261126T133538Z $(readlink -f runs/t19/LATEST 2>/dev/null; cat runs/t19/LATEST 2>/dev/null)"
keep() { for k in $KEEP_RUNS; do [ "$(readlink -f "$1")" = "$(readlink -f "$k" 2>/dev/null)" ] && return 0; done; return 1; }
L=$(mktemp)
for d in runs/t20/2026* runs/w2/2026* runs/t19/2026*; do [ -d "$d" ] || continue; keep "$d" && continue; echo "$d" >> $L; done
for d in runs/t16/bdecode* runs/t16/k2b-* runs/t16/k2-* runs/k18/*-specprof; do [ -d "$d" ] && echo "$d" >> $L; done
# old packages and bundles (queues f and g use pkg_c9531f9 / pkg_708b323)
for d in pkg_*; do case "$d" in pkg_c9531f9|pkg_708b323) ;; *) echo "$d" >> $L ;; esac; done
for f in scratch/pkg_*.tgz scratch/*.bundle; do case "$f" in *pkg_c9531f9.tgz|*pkg_708b323.tgz|*t58.bundle) ;; *) [ -e "$f" ] && echo "$f" >> $L ;; esac; done
# build trees: worktrees other than t58 are removed (branches stay in src/astral); other trees lose target/ only
WT=$(git -C src/astral worktree list --porcelain | awk '/^worktree /{print $2}' | grep -v -E "/src/astral$|/scratch/t58$")
for d in scratch/*/target src/astral-*/target; do [ -d "$d" ] || continue; p=$(readlink -f "${d%/target}"); echo "$WT" | grep -qx "$p" && continue; case "$p" in */scratch/t58) continue ;; esac; echo "$d" >> $L; done
T=0; while read -r p; do s=$(du -xsk "$p" 2>/dev/null | cut -f1); T=$((T + s)); done < $L
for p in $WT; do s=$(du -xsk "$p" 2>/dev/null | cut -f1); T=$((T + s)); done
echo "items: $(wc -l < $L) dirs/files + $(echo "$WT" | grep -c .) worktrees; total $((T / 1048576)) GiB"
if [ "$MODE" = dry ]; then sed -n '1,200p' $L | awk -F/ '{print $1"/"$2}' | sort | uniq -c; echo "worktrees:"; echo "$WT" | sed 's#.*/##' | tr '\n' ' '; echo; echo "kept G2 sets:"; for k in $KEEP_RUNS; do [ -d "$k" ] && echo "  $k"; done; rm -f $L; exit 0; fi
while read -r p; do ionice -c3 nice -n19 rm -rf -- "$p"; done < $L
for p in $WT; do git -C src/astral worktree remove --force "$p" 2>/dev/null || ionice -c3 nice -n19 rm -rf -- "$p"; done
git -C src/astral worktree prune
rm -f $L
df -h / | tail -1
