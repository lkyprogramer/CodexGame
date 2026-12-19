#!/usr/bin/env bash
# v3.0.482 G2 part 1: checks, the draft sweep near the start of the context, plain decode, the long-run crash test. Leaves production stopped.
set -u; O=$HOME/inkling-lab-v3/runs/q4/gl_g2; mkdir -p "$O"; source "$HOME/inkling-lab-v3/scratch/gl/gl_lib.sh"; B="python3 -IB scratch/gl/gl_bench.py"; J=$O/bench.jsonl
guard; prod_stop; sleep 4
gl_up base -c 204800 -ub 2048 -b 4096 $DRAFT --spec-draft-n-max 15 || { prod_start; exit 1; }
$B checks $J >> "$O/err.txt" 2>&1; log checks
for pm in 0 0.3 0.5; do for nm in 3 7 11 15; do $B speed $J name=greedy n_max=$nm p_min=$pm >> "$O/err.txt" 2>&1; done; done; log sweep
$B crash $J >> "$O/err.txt" 2>&1; log "crash test, server alive: $(kill -0 $GP 2>/dev/null && echo yes || echo no)"
gl_down
gl_up prob -c 204800 -ub 2048 -b 4096 $DRAFT --spec-draft-n-max 15 --spec-draft-sampling probabilistic && { for nm in 3 7 11 15; do $B speed $J name=prob n_max=$nm >> "$O/err.txt" 2>&1; done; gl_down; }
gl_up plain -c 204800 -ub 2048 -b 4096 && { $B speed $J name=plain >> "$O/err.txt" 2>&1; gl_down; }
guard; log PART1_DONE
