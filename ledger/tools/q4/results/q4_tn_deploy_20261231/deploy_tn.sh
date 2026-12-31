#!/usr/bin/env bash
# Puts the engine of TN / M4c and the repaired capture gateway into production's directory (user's go of 2026-12-30, on the condition that M4c is met).
# The service stays stopped; nothing is started here. usage: deploy_tn.sh <commit> <ledger version> check|install
set -euo pipefail
P=$HOME/qwen4-prod; L=$HOME/inkling-lab-v3; C=${1:0:8}; V=$2; MODE=$3; O=$L/runs/q4/conc; N=$L/runs/q4/bin/astral-q4-$C; G=$L/scratch/conc/capture_gw.py; TAG=pre-tn-20261230
no() { echo "$*: nothing changed"; exit 1; }
sha() { sha256sum "$1" | cut -d' ' -f1; }
[ "$(systemctl is-active openclaw-qwen38-next.service || true)" = inactive ] || no "service not stopped"
OLD=4282b9b74aafe23b9af35ae405b16ae1164cd3db08f2ad084bce7faab9eeffc3; RUN=28b0a590f33348df944fb7cef041147ae030fc1eb2c8dcec9416c1623b256b02
[ "$(sha $P/bin/astral)" = $OLD ] && [ "$(sha $P/run.sh)" = $RUN ] || no "unexpected engine or run.sh"
case $(sha $P/gateway/capture_gw.py) in fc729cda4a91c030*) ;; *) no "unexpected gateway";; esac
case $(sha $G) in 37ff302cf8527331*) ;; *) no "not the gateway that was tested";; esac
for f in $P/bin/astral.7d786405 $P/gateway/capture_gw.py.$TAG $P/IDENTITY.json.$TAG; do [ ! -e $f ] || no "$f exists"; done
grep -q TN_DONE $O/tn.status 2> /dev/null && [ "$(tail -1 $O/tn3.status 2> /dev/null | cut -d' ' -f2)" = TN3_MET ] && grep -q M4C_DONE $O/m4c/STATUS 2> /dev/null || no "TN or M4c is not finished"
[ -x $N ] || no "no binary $N"
NEW=$(sha $N); GNEW=$(sha $G)
grep -q "up, ${NEW:0:16}" $O/m4c/STATUS || no "M4c ran another binary"
python3 -I -c 'import ast, sys; ast.parse(open(sys.argv[1]).read())' $G || no "the gateway does not parse"
$N settings qwen4-rtx4090@3 > $O/deploy.tn.settings3.txt; $P/bin/astral settings qwen4-rtx4090@3 | cmp - $O/deploy.tn.settings3.txt || no "preset @3 differs"
echo "ready: engine $C ${NEW:0:16}, gateway ${GNEW:0:16}"; [ "$MODE" = install ] || exit 0
cp -p $P/bin/astral $P/bin/astral.7d786405; cp -p $P/gateway/capture_gw.py $P/gateway/capture_gw.py.$TAG; cp -p $P/IDENTITY.json $P/IDENTITY.json.$TAG
[ "$(sha $P/bin/astral.7d786405)" = $OLD ]
cp -p $N $P/bin/astral.new; mv $P/bin/astral.new $P/bin/astral
cp $G $P/gateway/capture_gw.py.new; chmod 644 $P/gateway/capture_gw.py.new; mv $P/gateway/capture_gw.py.new $P/gateway/capture_gw.py
python3 -IB - "$P" $NEW $GNEW $TAG $C $V <<'E'
import json, os, sys
p, new, gw, tag, c, v = sys.argv[1:]; f = p + "/IDENTITY.json"; d = json.load(open(f))
d["previous"] = {k: d[k] for k in ("fork", "binary_sha256", "run_sha256", "gateway_sha256", "rollback", "previous") if k in d}
d["source"] = f"CodexGame lab {v} (unquoted lists and tool names the model ends early; the repaired gateway; gates TN and TN3 met; M4c met every service check but not its task count, installed on the go of 2026-12-31)"
d["fork"] = "lkyprogramer/inkling-4090-engine main " + c[:7]
d["binary_sha256"], d["gateway_sha256"] = new, gw
d["rollback"] = f"cp bin/astral.7d786405 bin/astral; cp gateway/capture_gw.py.{tag} gateway/capture_gw.py; cp IDENTITY.json.{tag} IDENTITY.json; (restart if running)"
d["updated"] = f"2026-12-31 ({v})"
json.dump(d, open(f + ".new", "w"), indent=1, ensure_ascii=False); os.replace(f + ".new", f)
E
echo "installed $(date -u +%FT%TZ)"; sha256sum $P/bin/astral $P/bin/astral.7d786405 $P/gateway/capture_gw.py $P/gateway/capture_gw.py.$TAG $P/run.sh | sed "s#$HOME#~#"
[ "$(sha $P/bin/astral)" = $NEW ] && [ "$(sha $P/gateway/capture_gw.py)" = $GNEW ] && [ "$(sha $P/run.sh)" = $RUN ] && echo "files ok"
$P/bin/astral settings qwen4-rtx4090@3 | cmp - $O/deploy.tn.settings3.txt && echo "settings @3 ok"
echo "service: $(systemctl is-active openclaw-qwen38-next.service || true)"
