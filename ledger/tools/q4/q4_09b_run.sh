#!/usr/bin/env bash
# Q4-09b (contract: docs/07_tasks.md, Q4 M1 row, v3.0.183): QSA block selection and long-sequence state on real
# weights, one layer at a time, plus G7 (the raw-key ring and grouped scoring of v3.0.183 change no result).
# Prompt: the first 6144 ids of the longest kept E1 long-window job (en) of the Q4-09 run named by
# runs/q4/LATEST_Q409.
#   1. GPU (idle GPU, guard before and after each run): qwen4-gpu --dump-layers 1,3,39 (launches of 128 from
#      position 0) with ASTRAL_BINARY (gpu); then layers 3,39 again (gpu_r, the replay), with --score-bytes 1
#      (gpu_s: one query per scoring group) and with OLD_BINARY, the build before the ring (gpu_old);
#   2. CPU only (nice): qwen4-ref --layer l --input <the GPU input of layer l> for each layer, empty state;
#   3. q4_09b_cmp.py: the frozen gates. After a G7 PASS the gpu_r / gpu_s / gpu_old layer files are deleted
#      (their sha256 stay in cmp.json; the kept-block files stay).
# usage: q4_09b_run.sh ASTRAL_BINARY OLD_BINARY
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd) || exit 1
XB=${1:?astral binary}; OLD=${2:?binary before the raw-key ring}; LAYERS=1,3,39; L7=3,39; N=6144
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; PY="$LAB/venv-convert/bin/python"
R9=$(cat "$LAB/runs/q4/LATEST_Q409" 2>/dev/null); [ -s "$R9/e1.kept.jobs.jsonl" ] || { echo "no Q4-09 run" >&2; exit 1; }
O="$LAB/runs/q4/q409b_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" && echo "$O" > "$LAB/runs/q4/LATEST_Q409B" || exit 1
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$O/STATUS"; }
"$PY" -I -c 'import json, sys
jobs = [json.loads(l) for l in open(sys.argv[1]) if l.strip()]
j = max((j for j in jobs if j["kind"] == "e1l" and "/en/" in j["item"]), key=lambda j: len(j["ids"]))
open(sys.argv[2], "w").write(" ".join(map(str, j["ids"][:int(sys.argv[3])])) + "\n")
print(j["item"], len(j["ids"]))' "$R9/e1.kept.jobs.jsonl" "$O/ids.txt" $N > "$O/prompt.txt" || { log "prompt failed"; exit 1; }
log "prompt $(cat "$O/prompt.txt") first $N ids; binary $(sha256sum "$XB" | cut -c1-64); old $(sha256sum "$OLD" | cut -c1-64)"
gdump() {  # name binary layers [qwen4-gpu options]
  local name=$1 bin=$2 layers=$3 S c used; shift 3
  guard > "$O/guard_$name.0.txt" 2>&1 || { log "guard rc=3 before $name"; exit 3; }
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "GPU busy before $name: $used MiB used"; return 1; }
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 1000 > "$O/$name.mem" 2>/dev/null &
  S=$!
  timeout 1800 "$bin" qwen4-gpu "$M" "$O/$name" --capacity $N --dump-layers $layers "$@" @"$O/ids.txt" > "$O/$name.log" 2>&1; c=$?
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$name rc=$c peak $(sort -n "$O/$name.mem" | tail -1) MiB: $(tail -1 "$O/$name.log")"
  guard > "$O/guard_$name.1.txt" 2>&1 || { log "guard rc=3 after $name"; exit 3; }
  return $c
}
gdump gpu "$XB" $LAYERS || exit 1
gdump gpu_r "$XB" $L7 || log "gpu_r failed: G7 pending"
gdump gpu_s "$XB" $L7 --score-bytes 1 || log "gpu_s failed: G7 pending"
gdump gpu_old "$OLD" $L7 || log "gpu_old failed: G7 pending"
for l in ${LAYERS//,/ }; do
  nice -n 19 timeout 14400 "$XB" qwen4-ref "$M" "$O/ref.L$l" --layer $l --input "$O/gpu.L$l.in.f32" @"$O/ids.txt" > "$O/ref.L$l.log" 2>&1
  log "ref layer $l rc=$? $(tail -1 "$O/ref.L$l.log")"
done
"$PY" -I "$TOOLS/q4/q4_09b_cmp.py" "$O" $LAYERS $L7 > "$O/cmp.out" 2>&1; log "cmp rc=$? $(tail -1 "$O/cmp.out")"
if "$PY" -I -c 'import json, sys; sys.exit(0 if json.load(open(sys.argv[1]))["g7"]["pass"] is True else 1)' "$O/cmp.json" 2>/dev/null; then
  rm -f "$O"/gpu_r.L*.f32 "$O"/gpu_s.L*.f32 "$O"/gpu_old.L*.f32; log "G7 PASS: replay / grouped / old layer files deleted"
fi
log DONE
