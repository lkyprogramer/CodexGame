#!/bin/bash
# gate only: a "binary" that puts the capture gateway on 18344 and the real engine on 18345
C=$HOME/inkling-lab-v3/scratch/cap; A=("${@/#18344/18345}")
( while [ -d /proc/$$ ]; do python3 -I -B $C/capture_gw.py serve --listen 18344 --upstream 18345 --dir $HOME/inkling-lab-v3/runs/q4/cap481/capture --identity $HOME/qwen4-prod/IDENTITY.json --engine-pid $$; sleep 1; done ) &
exec $HOME/qwen4-prod/bin/astral "${A[@]}"
