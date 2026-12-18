#!/usr/bin/env bash
# L1 window 7 (v3.0.424): the HC v2 microbench (l1_hc_fused_bench2: dz_deep, mix_ilp, hc_fused2 against the deployed kernels),
# then the HX30 deploy (q4_deploy_hx30.sh restarts production on fork 74b45fe + ASTRAL_Q4_PAR=1).
# usage (from $LAB): (setsid bash scratch/q4_l1_w7.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/l1_w7"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PROD=openclaw-qwen38-next.service
cd "$LAB" || exit 1
guard > "$Q/guard_before.txt" 2>&1 || { log "guard rc=3 before"; exit 3; }
sudo -n /usr/bin/systemctl stop "$PROD"; log "prod stop rc=$?"
for i in $(seq 90); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
timeout 300 "$LAB/runs/q4/l1_hc/l1_hc_fused_bench2" > "$Q/MB_hc2.jsonl" 2>&1; log "MB rc=$?: $(grep -c '"test":"hc2"' "$Q/MB_hc2.jsonl") rows, $(grep -c '"bit_equal":false' "$Q/MB_hc2.jsonl") not bit-equal"
guard > "$Q/guard_mb.txt" 2>&1 || { log "guard rc=3 after MB: production left stopped"; exit 3; }
bash scratch/q4_deploy_hx30.sh > "$Q/deploy.txt" 2>&1; log "deploy rc=$?: $(tr '\n' ' ' < "$Q/deploy.txt" | cut -c1-300)"
[ "$(systemctl is-active "$PROD")" = active ] || { sudo -n /usr/bin/systemctl start "$PROD"; log "prod start rc=$? (fallback)"; }
log "L1_W7_DONE"
