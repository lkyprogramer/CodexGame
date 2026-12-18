#!/usr/bin/env bash
# 4090 lab cleanup of 2026-12-04, after K22-A 2a's merge (v3.0.163); docs/08_runbooks.md section 10. Explicit lists:
# the G2 set of the previous main (23b9c11, superseded by queue i's G2 of 4a2d128), candidate binaries of stages that are
# merged or closed (rebuildable from their fork branches), T58 / R17 binaries (both closed), and the packages of finished
# queues g, h, i. Kept: main's G2 set, the G2 runs contracts name (t20 20261203T164639Z, 20261203T145656Z, 20261126T133538Z),
# the binaries and packages of queues j and k (k22bp-34e0267, k22a2d-4a2d128, k22b8-b65552f, pkg_682d46f, pkg_20af0ff),
# pkg_c9531f9, scratch/t58 (the build tree). usage: lab_cleanup_20261204b.sh dry|run
set -u
MODE=${1:-dry}
cd ~/inkling-lab-v3 || exit 1
for k in "$(cat runs/t20/LATEST)" "$(cat runs/w2/LATEST)" "$(cat runs/t19/LATEST_C)"; do
  case "$k" in */20261204T035826Z | */20261204T031042Z | */20261204T033112Z-c) echo "LATEST still names an old G2 run: $k" >&2; exit 1 ;; esac
done
L=$(mktemp)
for p in runs/t20/20261204T035826Z runs/w2/20261204T031042Z runs/t19/20261204T033112Z-c; do echo "$p" >> $L; done
for b in 06e4bba 5be31e2 k22b-cbf2b7a k22c-12638f3 k22cd-08f0ab4 k22d-aa353e9 k22e-e545340 k22f-6cbd498 k22g-c0cc967 k22ge-7bdc123 \
         k22h-7d2f923 k22i-06a8500 k22n2-b4df56e k22n2b-6fdc393 k22n2c-6a0735f k22n2cr-3efd423 k22n2d-d6b66db k22n3-88284c8 \
         k22n3l-12b7613 k22n3ld-1c8787f k22n4-a16b8d4 merge-ae00dfb k22a2p-eca061b k22a2i8-e2f0f38 k22n2cd-23b9c11; do
  echo "runs/k22/astral-$b" >> $L
done
for p in runs/t58/astral-t58-a2855bc runs/t58/astral-t58-9f081cb runs/r17/astral-r17-4348ea4 pkg_708b323 pkg_dfc6d38 pkg_e6cd877 \
         scratch/pkg_708b323.tgz scratch/pkg_dfc6d38.tgz scratch/pkg_e6cd877.tgz; do echo "$p" >> $L; done
pgrep -f 'scratch/queue_20261204[jk]\.sh' > /dev/null && grep -qE 'k22bp-34e0267|k22a2d-4a2d128|k22b8-b65552f|pkg_682d46f|pkg_20af0ff' $L && { echo "list names a queued job's file" >&2; exit 1; }
T=0; N=0; while read -r p; do [ -e "$p" ] || continue; N=$((N + 1)); s=$(du -xsk "$p" | cut -f1); T=$((T + s)); [ "$MODE" = dry ] && echo "$s KiB $p"; done < $L
echo "items present: $N; total $((T / 1024)) MiB"
if [ "$MODE" = run ]; then
  while read -r p; do [ -e "$p" ] && ionice -c3 nice -n19 rm -rf -- "$p"; done < $L
  df -h / | tail -1
fi
rm -f $L
