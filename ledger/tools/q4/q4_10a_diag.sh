#!/usr/bin/env bash
# Q4-10a diagnosis (v3.0.192; CPU only, nice; no GPU): is the --tmax 1 arm wrong inside a layer, or only fed a
# different input by the layers before it?
#   1. q4_10a_diag.py: per-token departure of t1 from t128 at the dumped layers (input, output, update);
#   2. qwen4-ref --layer l --input t1.L<l>.in.f32 (empty state, the same ids) for l = 3, 39, then q4_09b_cmp.py on
#      (t1 output, that reference): the Q4-09b gates G5 / G6, which the t128 arm passed on its own inputs. G7 has no
#      files here and stays pending, so the cmp verdict line reads INCOMPLETE at best; only G5 / G6 count.
# usage: q4_10a_diag.sh ASTRAL_BINARY [Q4-10a dir]   (run from ~/inkling-lab-v3 under setsid)
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd) || exit 1
XB=${1:?astral binary}; R=${2:-$(cat "$LAB/runs/q4/LATEST_Q410A")}
Q="$LAB/runs/queue_20261205c"; [ -e "$Q" ] && exit 1
mkdir -p "$Q" || exit 1
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; PY="$LAB/venv-convert/bin/python"
[ -s "$R/ids.txt" ] && [ -s "$R/t1.L39.in.f32" ] || { log "no Q4-10a layer files in $R"; log QUEUE_DONE; exit 1; }
O="$R/diag_t1"; mkdir -p "$O" || exit 1
log "Q4-10a dir $R; binary $(sha256sum "$XB" | cut -c1-64)"
nice -n 19 "$PY" -I "$TOOLS/q4/q4_10a_diag.py" "$R" 1 128 3,39 > "$O/diag.out" 2>&1; log "diag rc=$?"
cp "$R/ids.txt" "$O/ids.txt"
for l in 3 39; do
  for e in in.f32 out.f32 kept.u32; do ln -sf "$R/t1.L$l.$e" "$O/gpu.L$l.$e"; done
  nice -n 19 timeout 14400 "$XB" qwen4-ref "$M" "$O/ref.L$l" --layer $l --input "$O/gpu.L$l.in.f32" @"$O/ids.txt" > "$O/ref.L$l.log" 2>&1
  log "ref layer $l rc=$? $(tail -1 "$O/ref.L$l.log")"
done
nice -n 19 "$PY" -I "$TOOLS/q4/q4_09b_cmp.py" "$O" 3,39 > "$O/cmp.out" 2>&1; log "cmp rc=$? $(tail -1 "$O/cmp.out")"
log "RESULT $(grep -E '^L|layer' "$O/cmp.out" | tr '\n' ' ' | cut -c1-600)"
log QUEUE_DONE
