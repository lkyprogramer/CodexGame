#!/usr/bin/env bash
# L4 window 27 (v3.0.431): selftest of fork bfbf945 (ASTRAL_Q4_PF_F16S: the 16-bit stream kernels as BF16 / f16 templates), then the
# HX38 gate (q4_hux38_gate.sh) when every case passes; production is stopped for the selftest and started again if the gate does not run.
# usage (from $LAB): (setsid bash scratch/q4_l4_w27.sh <package commit> <binary name> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/l4_w27"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; B=${2:?binary}; F="$LAB/runs/q4/bin/$B"; PROD=openclaw-qwen38-next.service
cd "$LAB" || exit 1
[ -x "$F" ] || { log "missing binary"; exit 1; }
guard > "$Q/guard_before.txt" 2>&1 || { log "guard rc=3 before"; exit 3; }
log "package $PC; F $(sha256sum "$F" | cut -c1-16)"
sudo -n /usr/bin/systemctl stop "$PROD"; log "prod stop rc=$?"
for i in $(seq 90); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
for v in $(compgen -v ASTRAL_); do unset "$v"; done
CUDA_MODULE_LOADING=EAGER timeout 1800 "$F" selftest > "$Q/S_selftest.txt" 2>&1
rc=$?; np=$(grep -c ^PASS "$Q/S_selftest.txt"); nf=$(grep -c ^FAIL "$Q/S_selftest.txt")
log "S rc=$rc $np PASS $nf FAIL; 16-bit cases: $(grep -E '_2048_[bh]' "$Q/S_selftest.txt" | cut -c1-60 | tr '\n' ' ')"
grep -E '_2048_[bh]' "$Q/S_selftest.txt" > "$Q/selftest_s16.txt"
guard > "$Q/guard_after.txt" 2>&1 || { log "guard rc=3 after: production left stopped"; exit 3; }
if [ $rc = 0 ] && [ "$nf" = 0 ] && [ "$(grep -c '_2048_h' "$Q/selftest_s16.txt")" = 6 ]; then
  log "starting HX38"
  (setsid bash scratch/q4_hux38_gate.sh "$PC" "$B" > /dev/null 2>&1 < /dev/null &)
else
  sudo -n /usr/bin/systemctl start "$PROD"; log "prod start rc=$? ($(systemctl is-active "$PROD"))"
fi
log "L4_W27_DONE"
