#!/bin/sh
# Qwen4-35B-A3B production. The settings are the binary's preset (bin/astral settings qwen4-rtx4090@1 prints them); a variable set
# here goes before the preset's, an empty one takes it away. The history of the settings up to v3.0.508 is in run.sh.pre-preset-*.
set -e
P="$HOME/qwen4-prod"
MODELS="$HOME/inkling-lab-v3/models"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
D="$P/draft/dflash2-ft-d2f2892f"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
OV="$MODELS/qwen4/swift-attn-overlay@b4be5d4"
cd "$P"
for v in $(env | sed -n 's/^\(ASTRAL_[A-Z0-9_]*\)=.*/\1/p'); do unset "$v"; done
export CUDA_MODULE_LOADING=EAGER
export ASTRAL_Q4_EXPERTS_GGUF="$IQ" ASTRAL_Q4_OVERLAY="$OV" ASTRAL_Q4_DRAFT_VOCAB="$P/draft_vocab_freq64k.txt"
export ASTRAL_CODEX_CATALOG="$P/codex_catalog.json"
export ASTRAL_REQUEST_LOG="$P/logs/requests.jsonl"
exec "$P/bin/astral" serve-qwen4 "$M" --draft "$D" --preset qwen4-rtx4090@1 --host 127.0.0.1 --port 18343 --name openclaw/Qwen4-35B-A3B
