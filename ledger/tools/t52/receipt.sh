#!/usr/bin/env bash
# T52 LPW02 receipt: run on the 4090 from a directory that contains this file and lpw*.py, contract.json. One GPU job at a time.
set -uo pipefail
source ~/inkling-lab-v3/env.sh
OUT=${1:?output dir}; mkdir -p "$OUT"
cd "$(dirname "${BASH_SOURCE[0]}")"
PY=~/inkling-lab-v3/venv-train/bin/python; M=~/inkling-lab-v3/models/varloop-native; IDS=${IDS:-~/inkling-lab-v3/runs/t17/inputs/ids.json}
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True LPW_CHUNK=${LPW_CHUNK:-4}
guard > "$OUT/guard_before.txt" 2>&1 || exit 3
{ sha256sum lpw*.py contract.json; sha256sum "$IDS" "$M/config.json" "$M/tokenizer.json" "$M/chat_template.jinja" "$M/model-00001-of-00001.safetensors"; $PY -c "import torch,transformers,safetensors,numpy,tokenizers;print(torch.__version__,torch.version.cuda,transformers.__version__,safetensors.__version__,numpy.__version__,tokenizers.__version__)"; nvidia-smi --query-gpu=driver_version,memory.used --format=csv,noheader; echo LPW_CHUNK=$LPW_CHUNK; date -u +%FT%TZ; } > "$OUT/identity.txt" 2>&1
: > "$OUT/status.txt"
run() { local name=$1; shift; echo "$name start $(date -u +%T)" >> "$OUT/status.txt"; "$@" > "$OUT/$name.txt" 2>&1; echo "$name rc=$?" >> "$OUT/status.txt"; }
CUDA_VISIBLE_DEVICES= run tiny $PY lpw02_tiny.py
run dequant $PY lpw02.py dequant $M
run module10 $PY lpw02.py module $M 10
run module21 $PY lpw02.py module $M 21
run realvjp $PY lpw02.py realvjp $M $IDS 64
run grad $PY lpw02.py grad $M $IDS 64
run train256 $PY lpw02.py train $M $IDS 256 25 1
run train512 $PY lpw02.py train $M $IDS 512 25 1
run train1024 $PY lpw02.py train $M $IDS 1024 25 1 --hash
guard > "$OUT/guard_after.txt" 2>&1; echo "guard_after rc=$?" >> "$OUT/status.txt"
echo "DONE $(date -u +%FT%TZ)" >> "$OUT/status.txt"
cat "$OUT/status.txt"
