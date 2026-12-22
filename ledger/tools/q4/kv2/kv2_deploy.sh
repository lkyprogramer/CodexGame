#!/usr/bin/env bash
# Deploy v3.0.498 to ~/qwen4-prod: the fork binary astral-q4-2a2e3318 (main 2a2e331, pushed) and ASTRAL_Q4_SESSIONS=4 (up to four
# sessions take turns, step 2 of the concurrent decode plan; gates of v3.0.497). User go 2026-12-22. Waits until the production request log has been
# idle at least 120 s, stops production, swaps, starts it, waits for ready and checks the process: binary, environment (the old one plus
# the one switch), the pool and sessions lines of the server log. If one of these fails, the old files are put back and production is started again.
# Then rs_prodchk.sh through nginx and p0d_http_check.py on the engine port. Any FAIL of the gates stops this script.
# Backups: bin/astral.4457dbb7, run.sh.pre-kv2-20261222, IDENTITY.json.pre-kv2-20261222.
# Rollback: sudo -n /usr/bin/systemctl stop openclaw-qwen38-next.service; cp bin/astral.4457dbb7 bin/astral;
#   cp run.sh.pre-kv2-20261222 run.sh; cp IDENTITY.json.pre-kv2-20261222 IDENTITY.json; sudo -n /usr/bin/systemctl start openclaw-qwen38-next.service
# usage (from $LAB): bash scratch/kv2/kv2_deploy.sh > runs/q4/deploy_kv2.txt 2>&1
set -eu
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service; NEW="$LAB/runs/q4/bin/astral-q4-2a2e3318"; G="$LAB/runs/q4/kv2"
NEW_SHA=7592dd013211976ecaab4adae514e9a14c5c1a5b8ae5e47bc88dd4d93fc9fcaf; OLD_SHA=16430d34330932b1a9197afb64a8be75b958d58a0fff907f96f9d5ecf4a9f94b
SL="$HOME/strata-0.2.3/run-iq3xxs.out"   # the unit's output file
grep -q "S1 vs S requests 102, same deltas 102, differing \[\]" "$G/gate2p/STATUS" && grep -q "S check 12 PASS 0 FAIL" "$G/gate2f/STATUS" && [ "$(grep -c ' PASS requests ' "$G/gate2h/STATUS")" = 14 ] && grep -q "all steps rc=0: True" "$G/http2/http_sum.txt" || { echo "gates not passed"; exit 1; }
[ "$(cat "$G/gate2h/STATUS" "$G/http2/http_sum.txt" "$G/http2/steps.txt" | grep -c FAIL || true)" = 0 ] || { echo "a gate has a FAIL"; exit 1; }
cd "$P"
[ "$(sha256sum "$NEW" | cut -d' ' -f1)" = "$NEW_SHA" ] || { echo "new binary sha mismatch"; exit 1; }
[ "$(sha256sum bin/astral | cut -d' ' -f1)" = "$OLD_SHA" ] || { echo "prod binary is not 4457dbb"; exit 1; }
bash "$LAB/pkg/tools/driver_guard.sh" check "$LAB/evidence/driver-baseline.txt" > /dev/null 2>&1 || { echo "guard rc=3 before"; exit 3; }
for f in bin/astral.4457dbb7 run.sh.pre-kv2-20261222 IDENTITY.json.pre-kv2-20261222; do [ -e "$f" ] && { echo "$f exists"; exit 1; }; done
[ "$(grep -c '^# 2026-12-22 (v3.0.496' run.sh)" = 1 ] && [ "$(grep -c '^export ASTRAL_Q4_KVPOOL=5120$' run.sh)" = 1 ] && ! grep -q Q4_SESSIONS run.sh || { echo "run.sh not as expected"; exit 1; }
envof() { tr '\0' '\n' < "/proc/$(systemctl show -p MainPID --value $PROD)/environ" | grep '^ASTRAL_' | sort; }
E0=$(envof); RL="$P/logs/requests.jsonl"
for _ in $(seq 30); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 30; done
[ "$idle" -ge 120 ] || { echo "request log busy (idle $idle s): not stopping production"; exit 1; }
echo "$(date +%T) request log idle $idle s"
cp -p bin/astral bin/astral.4457dbb7; cp -p run.sh run.sh.pre-kv2-20261222; cp -p IDENTITY.json IDENTITY.json.pre-kv2-20261222
cp "$NEW" bin/astral.new; chmod 755 bin/astral.new
start() {
  sudo -n /usr/bin/systemctl start "$PROD"
  for i in $(seq 1 72); do sleep 5; curl -sf -m 3 http://127.0.0.1:18345/ready > /dev/null 2>&1 && { echo "$(date +%T) production ready after $((i*5)) s"; return 0; }; done
  echo "production not ready after 360 s"; return 1
}
back() {
  echo "ROLLBACK: $1"; sudo -n /usr/bin/systemctl stop "$PROD" || true
  cp -p bin/astral.4457dbb7 bin/astral.new && mv bin/astral.new bin/astral; cp -p run.sh.pre-kv2-20261222 run.sh; cp -p IDENTITY.json.pre-kv2-20261222 IDENTITY.json
  start || true; echo "production $(systemctl is-active "$PROD"), old version"; echo DEPLOY_ROLLED_BACK; exit 1
}
sudo -n /usr/bin/systemctl stop "$PROD"; echo "$(date +%T) production stopped ($(systemctl is-active "$PROD" || true))"
L0=$(stat -c %s "$SL")
mv bin/astral.new bin/astral
python3 -IB - "$P" <<'PY' || back "run.sh / IDENTITY.json not written"
import hashlib, json, os, sys
P = sys.argv[1]
s = open(P + "/run.sh").read()
c, e = "# 2026-12-22 (v3.0.496", "export ASTRAL_Q4_KVPOOL=5120\n"
assert s.count(c) == 1 and s.count(e) == 1
rb = "cp bin/astral.4457dbb7 bin/astral; cp run.sh.pre-kv2-20261222 run.sh; cp IDENTITY.json.pre-kv2-20261222 IDENTITY.json"
s = s.replace(c, "# 2026-12-22 (v3.0.498, KV-2 gate v3.0.497): fork 2a2e331 + ASTRAL_Q4_SESSIONS=4 (up to four requests take turns, the main one\n"
              "# first; states move to and from the host between the turns; the same output bits). Rollback: %s; restart.\n" % rb + c, 1)
s = s.replace(e, e + "export ASTRAL_Q4_SESSIONS=4\n", 1)
open(P + "/run.sh.tmp", "w").write(s); os.chmod(P + "/run.sh.tmp", 0o755); os.replace(P + "/run.sh.tmp", P + "/run.sh")
sha = lambda f: hashlib.sha256(open(f, "rb").read()).hexdigest()
old = json.load(open(P + "/IDENTITY.json"))
prev = {k: old[k] for k in ("fork", "binary_sha256", "run_sha256")}
prev["rollback"] = rb + "; (restart if running)"
prev["previous"] = old["previous"]
new = dict(old)
new.update(source="CodexGame lab v3.0.498 (requests take turns, gate v3.0.497)", fork="lkyprogramer/inkling-4090-engine main 2a2e331",
           binary_sha256=sha(P + "/bin/astral"), run_sha256=sha(P + "/run.sh"), updated="2026-12-22 (v3.0.498, ASTRAL_Q4_SESSIONS=4)",
           env_added="ASTRAL_Q4_SESSIONS=4", rollback=prev["rollback"], previous=prev)
open(P + "/IDENTITY.json.tmp", "w").write(json.dumps(new, indent=1)); os.replace(P + "/IDENTITY.json.tmp", P + "/IDENTITY.json")
print("run.sh", new["run_sha256"][:16], "binary", new["binary_sha256"][:16])
PY
sh -n run.sh || back "run.sh does not parse"
start || back "not ready"
MP=$(systemctl show -p MainPID --value "$PROD")
[ "$(sha256sum "/proc/$MP/exe" | cut -d' ' -f1)" = "$NEW_SHA" ] || back "running binary is not the new one"
D=$(diff <(echo "$E0") <(envof) | grep '^[<>]' || true)
[ "$D" = "> ASTRAL_Q4_SESSIONS=4" ] || back "environment differs by more than the switch"
[ "$(tail -c +$((L0 + 1)) "$SL" | grep -c 'KV pool of 5120 MiB')" = 1 ] && [ "$(tail -c +$((L0 + 1)) "$SL" | grep -c 'requests take turns')" = 1 ] || back "no pool or sessions line in the server log"
echo "production $(systemctl is-active "$PROD"); running binary $(sha256sum "/proc/$MP/exe" | cut -c1-16); environment: the old one and ASTRAL_Q4_SESSIONS=4; free $(nvidia-smi --query-gpu=memory.free --format=csv,noheader)"
tail -c +$((L0 + 1)) "$SL" | grep -E 'KV pool|take turns'
bash "$LAB/pkg/tools/driver_guard.sh" check "$LAB/evidence/driver-baseline.txt" > /dev/null 2>&1 && echo "guard unchanged" || echo "guard rc=3 after"
echo "== rs_prodchk.sh (through nginx 127.0.0.1:28343; the key is never printed)"
bash "$LAB/scratch/rs/rs_prodchk.sh" || echo "rs_prodchk rc=$?"
echo "== p0d_http_check.py on the engine port 18345"
python3 -IB "$LAB/scratch/p0d/p0d_http_check.py" 127.0.0.1 18345 || echo "p0d_http_check rc=$?"
echo "panic lines since the start: $(tail -c +$((L0 + 1)) "$SL" | grep -c panick || true); free $(nvidia-smi --query-gpu=memory.free --format=csv,noheader)"
echo DEPLOY_DONE
