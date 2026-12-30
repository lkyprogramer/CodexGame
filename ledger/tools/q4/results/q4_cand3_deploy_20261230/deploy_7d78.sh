#!/usr/bin/env bash
# v3.0.541: put engine 7d786405 and preset @3 into production's directory. The service stays stopped; nothing is started here.
set -euo pipefail
P=$HOME/qwen4-prod; L=$HOME/inkling-lab-v3; N=$L/runs/q4/bin/astral-q4-7d786405; TAG=pre-cand3-20261230
[ "$(systemctl is-active openclaw-qwen38-next.service || true)" = inactive ] || { echo "service not stopped: nothing changed"; exit 1; }
sha() { sha256sum "$1" | cut -d' ' -f1; }
OLD=e9c19650a9050e60cf5bac178d0ed05b219c5664e70e278ebb8e65a87fe474db
NEW=4282b9b74aafe23b9af35ae405b16ae1164cd3db08f2ad084bce7faab9eeffc3
[ "$(sha $P/bin/astral)" = $OLD ] && [ "$(sha $N)" = $NEW ] || { echo "unexpected binary: nothing changed"; exit 1; }
[ "$(sha $P/run.sh)" = ff3eef3a25ede17098ba7d1efae0d50c3b4f37ad11b93604550108e8bc8c6b1a ] || { echo "unexpected run.sh: nothing changed"; exit 1; }
for f in $P/bin/astral.37de8010 $P/run.sh.$TAG $P/IDENTITY.json.$TAG; do [ ! -e $f ] || { echo "$f exists: nothing changed"; exit 1; }; done
$N settings qwen4-rtx4090@3 > $L/runs/q4/conc/deploy.settings3.txt
cp -p $P/bin/astral $P/bin/astral.37de8010; cp -p $P/run.sh $P/run.sh.$TAG; cp -p $P/IDENTITY.json $P/IDENTITY.json.$TAG
[ "$(sha $P/bin/astral.37de8010)" = $OLD ]
cp -p $N $P/bin/astral.new; mv $P/bin/astral.new $P/bin/astral
sed 's/qwen4-rtx4090@1/qwen4-rtx4090@3/g' $P/run.sh.$TAG > $P/run.sh.new; chmod 755 $P/run.sh.new; mv $P/run.sh.new $P/run.sh; sh -n $P/run.sh
python3 -IB - "$P" $NEW "$(sha $P/run.sh)" $TAG <<'E'
import json, os, sys
p, new, run, tag = sys.argv[1:]; f = p + "/IDENTITY.json"; d = json.load(open(f))
prev = {k: d[k] for k in ("fork", "binary_sha256", "run_sha256", "rollback", "previous") if k in d}
d["source"] = "CodexGame lab v3.0.541 (long-context concurrency, the 18 PRs of 12-29; gates v3.0.538 and v3.0.539)"
d["fork"] = "lkyprogramer/inkling-4090-engine main 7d78640"
d["binary_sha256"], d["run_sha256"] = new, run
d["rollback"] = f"cp bin/astral.37de8010 bin/astral; cp run.sh.{tag} run.sh; cp IDENTITY.json.{tag} IDENTITY.json; (restart if running)"
d["updated"] = "2026-12-30 (v3.0.541)"; d["previous"] = prev
json.dump(d, open(f + ".new", "w"), indent=1, ensure_ascii=False); os.replace(f + ".new", f)
E
echo "installed $(date -u +%FT%TZ)"; sha256sum $P/bin/astral $P/bin/astral.37de8010 $P/run.sh $P/run.sh.$TAG
diff $P/run.sh.$TAG $P/run.sh || true
$P/bin/astral settings qwen4-rtx4090@3 | cmp - $L/runs/q4/conc/deploy.settings3.txt && echo "settings @3 ok"
python3 -IB -c "import json,os;d=json.load(open(os.path.expanduser('~/qwen4-prod/IDENTITY.json')));print({k:d[k] for k in ('fork','binary_sha256','run_sha256','rollback','updated')});print('previous',d['previous']['fork'])"
echo "service: $(systemctl is-active openclaw-qwen38-next.service || true)"
