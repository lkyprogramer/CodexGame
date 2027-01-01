#!/usr/bin/env bash
# CPU gate and release build of what is left of the PR batch (#100 and #108 taken out by rules_prs3.txt (4)); writes prs4.go
cd "$HOME/inkling-lab-v3" || exit 1; bash scratch/conc/ci_gate.sh prs4 || exit 1
bash runs/q4/r29/build.sh prs4 7e6a0ecfd467047bee36a5e39761ad42e181a201 2>&1 | tail -3 | tee /tmp/prs4.b; grep -q "BUILD rc 0" /tmp/prs4.b || exit 1; rm -f /tmp/prs4.b
N=astral-q4-7e6a0ecf; cp runs/q4/r29/prs4/rel/release/astral runs/q4/bin/$N; echo "$N $(sha256sum runs/q4/bin/$N | cut -c1-16)" | tee runs/q4/conc/prs4.go
