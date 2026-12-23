#!/usr/bin/env bash
# selftest group by group beside the idle production service; each group is its own process, killed when free device memory falls
# under 400 MiB or a request arrives (then the script ends).  usage: groups.sh <binary> <out name>
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1; cd "$LAB" || exit 1
B=$1; O="$LAB/evidence/prs/groups_$2"; mkdir -p "$O"; RL="$HOME/qwen4-prod/logs/requests.jsonl"
guard > "$O/guard0.txt" 2>&1 || { echo "guard rc=3"; exit 3; }
[ $(( $(date +%s) - $(stat -c %Y "$RL") )) -ge 120 ] || { echo "production busy"; exit 1; }
m0=$(stat -c %Y "$RL"); G=$(ASTRAL_SELFTEST_ONLY=none "$B" selftest 2>&1 | sed -n 's/.*known: \(.*\)).*/\1/p' | tr -d ' ' | tr ',' ' ')
ok=0; mem=""; bad=""; cases=0; low=99999
for g in $G; do
  ASTRAL_SELFTEST_ONLY=$g nice -n 19 timeout 300 "$B" selftest > "$O/$g.txt" 2>&1 & p=$!; why=""
  while kill -0 $p 2>/dev/null; do f=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits); [ "$f" -lt "$low" ] && low=$f
    [ "$f" -lt 400 ] && { kill $p 2>/dev/null; why=memory; }; [ "$(stat -c %Y "$RL")" != "$m0" ] && { kill $p 2>/dev/null; why=request; }; sleep 0.15; done
  wait $p; rc=$?
  [ "$why" = request ] && { echo "a request arrived at $g: stop"; break; }
  if [ "$why" = memory ] || grep -q -i 'out of memory\|OUT_OF_MEMORY' "$O/$g.txt"; then mem="$mem $g"; elif [ $rc = 0 ]; then ok=$((ok+1)); n=$(tail -1 "$O/$g.txt" | sed -n 's#^\([0-9]*\) / .*#\1#p'); cases=$((cases + ${n:-0})); else bad="$bad $g($rc)"; fi
done
echo "groups $(echo $G | wc -w) passed $ok cases $cases; no memory:${mem:- none}; failed:${bad:- none}; least free $low MiB"
for b in $bad; do tail -3 "$O/${b%%(*}.txt" | cut -c1-250; done
guard > "$O/guard1.txt" 2>&1; echo "guard rc=$?"; echo "production $(systemctl is-active openclaw-qwen38-next.service) ready $(curl -s -m 3 -o /dev/null -w '%{http_code}' http://127.0.0.1:18345/ready)"
