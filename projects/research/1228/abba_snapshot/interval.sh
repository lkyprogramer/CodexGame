set -eu
umask 077
cd "$HOME/inkling-lab-v3"
P="$HOME/qwen4-prod"; S=openclaw-qwen38-next.service; TAG=p1fix_20261226_0123; Q="$PWD/runs/q4/$TAG"
A=eca7f6b879f4974ab5bdd0d49b3094cad23887d6e29634693f513d3d4506d79b
PREV="$Q"; TAG=p23fix_20261226_1015; Q="$PWD/runs/q4/$TAG"; LAB="$PWD"; B0=457c46a712c5e37b6fed9ad861f0bd6f93161dd3c0a21e1689c81f744cc62b3e
LAST="$Q"; TAG=q4_abba_20261227_0226; Q="$LAB/runs/q4/$TAG"; B1=25f8331190ef4b876153d258d449d056d4958c676f98e56f3bd7542fa3fc1bf7
cd "$LAB"; lease="$LAB/runs/q4/.gpu-maintenance"
set -o pipefail
source "$LAB/env.sh" >/dev/null 2>&1
stamp(){ echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/interval.txt"; }
clear_for_transfer() {
    test "$(cat "$lease/owner")" = "$TAG"
    test "$(systemctl is-active "$S" || true)" = inactive
    test -z "$(ss -Hlt '( sport = :18344 or sport = :18355 )')"
    test -z "$(nvidia-smi --query-compute-apps=pid --format=csv,noheader)"
    test "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)" -lt 1024
    (cd "$P"; sha256sum --quiet -c "$Q/original.sha256")
    test "$(sha256sum "$Q/baseline" | cut -c1-64)" = "$B0"
    test "$(sha256sum "$Q/current" | cut -c1-64)" = "$B1"
    guard
}
test -e "$Q/guard-before_paired_A1.log" || exit 0
test ! -f "$Q/interval.done" || exit 0
test "$(grep -c 'finished default_' "$Q/live.status")" = 8
test "$(grep -c 'start paired_' "$Q/live.status" || :)" = 0
clear_for_transfer
test ! -e "$lease/pr24.active" && test ! -e "$lease/pr24.returned" && test ! -e "$lease/pr24.ready" || exit 1
stamp offer
printf 'PR24 only. Claim by atomic rename within 20 min. Return after driver guard, port release and GPU idle.\n' > "$lease/pr24.ready"
for n in $(seq 240); do
   if test ! -e "$lease/pr24.ready"; then break; fi
   sleep 5
done
if mv "$lease/pr24.ready" "$Q/expired" 2>/dev/null; then
   stamp unclaimed
else
   stamp claimed
   until test -f "$lease/pr24.returned"; do sleep 10;done
   test ! -e "$lease/pr24.active"
   stamp returned
   mv "$lease/pr24.returned" "$Q/interval.receipt"
fi
clear_for_transfer
stamp rechecked
touch "$Q/interval.done"
