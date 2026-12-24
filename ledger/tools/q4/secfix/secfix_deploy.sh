#!/usr/bin/env bash
# Deploy v3.0.506 to ~/qwen4-prod: the fork binary astral-q4-3926366e (main 3926366, pushed: security fix batches 1-3, gates and the
# real-client HTTP gate secfix/sechttp3 of v3.0.506), no environment change. User go 2026-12-24. Waits until the production request log has been idle at
# least 120 s, stops production, swaps the binary, starts it, waits for ready and checks the process: binary, draft directory, the same
# environment, the lines of the server log. If one of these fails, the old files are put back and production is started again. Then
# rs_prodchk.sh through nginx and p0d_http_check.py on the engine port.
# Rollback: sudo -n /usr/bin/systemctl stop openclaw-qwen38-next.service; cp bin/astral.ef90d896 bin/astral;
#   cp run.sh.pre-secfix-20261224 run.sh; cp IDENTITY.json.pre-secfix-20261224 IDENTITY.json; sudo -n /usr/bin/systemctl start openclaw-qwen38-next.service
# usage (from $LAB): bash scratch/secfix/secfix_deploy.sh > runs/q4/deploy_secfix.txt 2>&1
set -eu
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service; NEW="$LAB/runs/q4/bin/astral-q4-3926366e"; G="$LAB/runs/q4/secfix/sechttp3"
NEW_SHA=e05c3391c7c5d4b2b81190d4ca06ef25b2747cd920b73847504a06d088e89f56; OLD_SHA=5f10f2509ec438edcfe914f5be98010c9299a74d6f9655968f67e936e08557f8
DRAFT="$P/draft/dflash2-ft-0bcffd1d"; SL="$HOME/strata-0.2.3/run-iq3xxs.out"   # SL: the unit's output file
grep -q "$NEW_SHA" "$G/WRAP.txt" && grep -q "all steps rc=0: True" "$G/http_sum.txt" && [ "$(cat "$G/http_sum.txt" "$G/steps.txt" | grep -c FAIL || true)" = 0 ] || { echo "HTTP gate not passed"; exit 1; }
cd "$P"
[ "$(sha256sum "$NEW" | cut -d' ' -f1)" = "$NEW_SHA" ] || { echo "new binary sha mismatch"; exit 1; }
[ "$(sha256sum bin/astral | cut -d' ' -f1)" = "$OLD_SHA" ] || { echo "prod binary is not ef90d89"; exit 1; }
bash "$LAB/pkg/tools/driver_guard.sh" check "$LAB/evidence/driver-baseline.txt" > /dev/null 2>&1 || { echo "guard rc=3 before"; exit 3; }
for f in bin/astral.ef90d896 run.sh.pre-secfix-20261224 IDENTITY.json.pre-secfix-20261224; do [ -e "$f" ] && { echo "$f exists"; exit 1; }; done
[ "$(grep -c '^# 2026-12-23 (v3.0.503' run.sh)" = 1 ] || { echo "run.sh not as expected"; exit 1; }
envof() { tr '\0' '\n' < "/proc/$(systemctl show -p MainPID --value $PROD)/environ" | grep '^ASTRAL_' | sort; }
E0=$(envof); RL="$P/logs/requests.jsonl"
for _ in $(seq 30); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 30; done
[ "$idle" -ge 120 ] || { echo "request log busy (idle $idle s): not stopping production"; exit 1; }
echo "$(date +%T) request log idle $idle s"
cp -p bin/astral bin/astral.ef90d896; cp -p run.sh run.sh.pre-secfix-20261224; cp -p IDENTITY.json IDENTITY.json.pre-secfix-20261224
cp "$NEW" bin/astral.new; chmod 755 bin/astral.new
start() {
  sudo -n /usr/bin/systemctl start "$PROD"
  for i in $(seq 1 72); do sleep 5; curl -sf -m 3 http://127.0.0.1:18345/ready > /dev/null 2>&1 && { echo "$(date +%T) production ready after $((i*5)) s"; return 0; }; done
  echo "production not ready after 360 s"; return 1
}
back() {
  echo "ROLLBACK: $1"; sudo -n /usr/bin/systemctl stop "$PROD" || true
  cp -p bin/astral.ef90d896 bin/astral.new && mv bin/astral.new bin/astral; cp -p run.sh.pre-secfix-20261224 run.sh; cp -p IDENTITY.json.pre-secfix-20261224 IDENTITY.json
  start || true; echo "production $(systemctl is-active "$PROD"), old version"; echo DEPLOY_ROLLED_BACK; exit 1
}
sudo -n /usr/bin/systemctl stop "$PROD"; echo "$(date +%T) production stopped ($(systemctl is-active "$PROD" || true))"
L0=$(stat -c %s "$SL")
mv bin/astral.new bin/astral
python3 -IB - "$P" <<'PY' || back "run.sh / IDENTITY.json not written"
import hashlib, json, os, sys
P = sys.argv[1]
s = open(P + "/run.sh").read()
c = "# 2026-12-23 (v3.0.503"
assert s.count(c) == 1
rb = "cp bin/astral.ef90d896 bin/astral; cp run.sh.pre-secfix-20261224 run.sh; cp IDENTITY.json.pre-secfix-20261224 IDENTITY.json"
s = s.replace(c, "# 2026-12-24 (v3.0.506): fork 3926366 binary (security fix batches 1-3), no environment change; the same output bits. /health answers\n"
              "# 503 once the engine stopped; /v1/responses tool names have at most 128 bytes, tool text 4 MiB. Rollback: %s; restart.\n" % rb + c, 1)
open(P + "/run.sh.tmp", "w").write(s); os.chmod(P + "/run.sh.tmp", 0o755); os.replace(P + "/run.sh.tmp", P + "/run.sh")
sha = lambda f: hashlib.sha256(open(f, "rb").read()).hexdigest()
old = json.load(open(P + "/IDENTITY.json"))
prev = {k: old[k] for k in ("fork", "binary_sha256", "run_sha256")}
prev["rollback"] = rb + "; (restart if running)"
prev["previous"] = old["previous"]
new = dict(old)
new.update(source="CodexGame lab v3.0.506 (security fix batches 1-3)", fork="lkyprogramer/inkling-4090-engine main 3926366",
           binary_sha256=sha(P + "/bin/astral"), run_sha256=sha(P + "/run.sh"), updated="2026-12-24 (v3.0.506)",
           env_added="", rollback=prev["rollback"], previous=prev)
open(P + "/IDENTITY.json.tmp", "w").write(json.dumps(new, indent=1)); os.replace(P + "/IDENTITY.json.tmp", P + "/IDENTITY.json")
print("run.sh", new["run_sha256"][:16], "binary", new["binary_sha256"][:16])
PY
sh -n run.sh || back "run.sh does not parse"
[ "$(grep -v '^#' run.sh | sha256sum)" = "$(grep -v '^#' run.sh.pre-secfix-20261224 | sha256sum)" ] || back "run.sh differs by more than comments"
start || back "not ready"
MP=$(systemctl show -p MainPID --value "$PROD")
[ "$(sha256sum "/proc/$MP/exe" | cut -d' ' -f1)" = "$NEW_SHA" ] || back "running binary is not the new one"
tr '\0' '\n' < "/proc/$MP/cmdline" | grep -A1 -x -e --draft | tail -1 | grep -qxF "$DRAFT" || back "not running with the fine-tuned draft"
[ "$E0" = "$(envof)" ] || back "environment differs"
NL=$(tail -c +$((L0 + 1)) "$SL")
for l in 'KV pool of 5120 MiB' 'requests take turns' 'in one verify: up to 8 rows' 'drafts are drawn at 0.7 times' 'one for several conversations: true'; do
  [ "$(echo "$NL" | grep -c "$l")" = 1 ] || back "server log lacks: $l"
done
echo "production $(systemctl is-active "$PROD"); running binary $(sha256sum "/proc/$MP/exe" | cut -c1-16); draft ${DRAFT#$P/}; environment unchanged ($(echo "$E0" | wc -l) variables); free $(nvidia-smi --query-gpu=memory.free --format=csv,noheader)"
bash "$LAB/pkg/tools/driver_guard.sh" check "$LAB/evidence/driver-baseline.txt" > /dev/null 2>&1 && echo "guard unchanged" || echo "guard rc=3 after"
echo "== rs_prodchk.sh (through nginx 127.0.0.1:28343; the key is never printed)"
bash "$LAB/scratch/rs/rs_prodchk.sh" || echo "rs_prodchk rc=$?"
echo "== p0d_http_check.py on the engine port 18345"
python3 -IB "$LAB/scratch/p0d/p0d_http_check.py" 127.0.0.1 18345 || echo "p0d_http_check rc=$?"
echo "panic lines since the start: $(tail -c +$((L0 + 1)) "$SL" | grep -c panick || true); free $(nvidia-smi --query-gpu=memory.free --format=csv,noheader)"
echo DEPLOY_DONE
