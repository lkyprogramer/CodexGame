#!/usr/bin/env bash
# v3.0.482 G2 part 2: draft settings as server flags (the per-request fields do nothing), the crash test with a larger stack, depth, prefill by -ub, 200K. Production is already stopped and stays so.
set -u; O=$HOME/inkling-lab-v3/runs/q4/gl_g2; source "$HOME/inkling-lab-v3/scratch/gl/gl_lib.sh"; B="python3 -IB scratch/gl/gl_bench.py"; J=$O/bench.jsonl
[ "$(systemctl is-active $U)" = active ] && { log "production is active"; exit 1; }; guard
C="-c 204800 -b 4096"; P="--spec-draft-sampling probabilistic"
sp() { gl_up "$1" $C -ub 2048 $DRAFT $2 && { $B speed $J "name=S $2" >> "$O/err.txt" 2>&1; gl_down; }; }
for n in 3 4 5 7 10; do sp p$n "--spec-draft-n-max $n $P"; done
sp g5 "--spec-draft-n-max 5"; sp p7m3 "--spec-draft-n-max 7 --spec-draft-p-min 0.3 $P"; sp p15m4 "--spec-draft-n-max 15 --spec-draft-p-min 0.4 $P"
BEST=$($B best $J); log "best draft flags: $BEST"
DRAFT0=$DRAFT; DRAFT=$(echo "$DRAFT" | sed 's/draft-dflash2/ngram-mod,draft-dflash2/'); sp ng "$BEST"; mv "$O/serve_ng.txt" "$O/serve_ngram.txt"
python3 -IB - "$J" "$BEST" <<'E'
import json, sys
L = open(sys.argv[1]).read().splitlines(); k = "S " + sys.argv[2]; idx = [i for i, l in enumerate(L) if '"speed"' in l and json.loads(l)["cfg"] == k][-6:]
for i in idx: r = json.loads(L[i]); r["cfg"] = "N ngram-mod " + sys.argv[2]; L[i] = json.dumps(r)
open(sys.argv[1], "w").write("\n".join(L) + "\n")
E
DRAFT=$DRAFT0
( ulimit -s 1048576 && gl_up stack $C -ub 2048 $DRAFT $BEST && { $B crash $J >> "$O/err.txt" 2>&1; log "crash test with a 1 GiB stack, server alive: $(kill -0 $GP 2>/dev/null && echo yes || echo no)"; gl_down; } )
for ub in 512 2048 4096; do gl_up ub$ub $C -ub $ub $DRAFT $BEST && { $B prefill $J name=ub$ub >> "$O/err.txt" 2>&1; [ $ub = 2048 ] && { for d in 32000 128000; do $B speed $J "name=D best" depth=$d >> "$O/err.txt" 2>&1; done; }
  ( while :; do nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits; sleep 1; done > "$O/vram_ub$ub.txt" ) & V=$!; [ $ub != 512 ] && $B long $J >> "$O/err.txt" 2>&1; sleep 2; kill $V; log "VRAM peak with a 200K prompt (ub $ub): $(sort -n "$O/vram_ub$ub.txt" | tail -1) MiB"; gl_down; }; done
gl_up plainD $C -ub 2048 && { for d in 32000 128000; do $B speed $J "name=D plain" depth=$d >> "$O/err.txt" 2>&1; done; gl_down; }
guard; log PART2_DONE
