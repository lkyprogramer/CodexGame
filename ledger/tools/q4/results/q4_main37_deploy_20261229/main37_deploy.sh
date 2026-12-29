#!/usr/bin/env bash
# Deploy v3.0.529 to ~/qwen4-prod: the fork binary astral-q4-37de8010 (main 37de801, pushed); same run.sh, draft and port. Production is
# running 52f00d6: it is stopped only after 60 s without a request. Gates: v3.0.526 and v3.0.528. User go 2026-12-29.
# If a check fails, the old files are put back and started.
# Rollback: sudo -n /usr/bin/systemctl stop openclaw-qwen38-next.service; cp bin/astral.52f00d60 bin/astral;
#   cp IDENTITY.json.pre-main37-20261229 IDENTITY.json; sudo -n /usr/bin/systemctl start openclaw-qwen38-next.service
# usage (from $LAB): bash scratch/gov/main37_deploy.sh [check] > runs/q4/deploy_main37.txt 2>&1
set -eu
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
export LC_ALL=C
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service; NEW="$LAB/runs/q4/bin/astral-q4-37de8010"
OLD_SHA=eca7f6b879f4974ab5bdd0d49b3094cad23887d6e29634693f513d3d4506d79b; NEW_SHA=e9c19650a9050e60cf5bac178d0ed05b219c5664e70e278ebb8e65a87fe474db; RUN_SHA=ff3eef3a25ede17098ba7d1efae0d50c3b4f37ad11b93604550108e8bc8c6b1a; DRAFT="$P/draft/dflash2-ft-d2f2892f"
SL="$HOME/strata-0.2.3/run-iq3xxs.out"; RL="$P/logs/requests.jsonl"
sha() { sha256sum "$1" | cut -d' ' -f1; }
cd "$P"
for H in "$LAB/runs/q4/gov/r28h2B" "$LAB/runs/q4/gov/r28h3B"; do
  grep -q "$NEW_SHA" "$H/WRAP.txt" && grep -q "http gate rc=0" "$H/WRAP.txt" && ! grep -q FAIL "$H/http_sum.txt" || { echo "HTTP gate not passed: $H"; exit 1; }
done
[ "$(sha "$NEW")" = "$NEW_SHA" ] && [ "$(sha bin/astral)" = "$OLD_SHA" ] || { echo "a binary is not the expected one"; exit 1; }
[ "$(sha run.sh)" = "$RUN_SHA" ] || { echo "run.sh is not the expected one"; exit 1; }
for f in bin/astral.52f00d60 IDENTITY.json.pre-main37-20261229; do [ -e "$f" ] && { echo "$f exists"; exit 1; }; done
D=$(diff <(bin/astral settings qwen4-rtx4090@1 | grep -v '^#') <("$NEW" settings qwen4-rtx4090@1 | grep -v '^#')) || { echo "the preset differs: $D"; exit 1; }
echo "preset the same in both binaries (comments aside)"
bash "$LAB/pkg/tools/driver_guard.sh" check "$LAB/evidence/driver-baseline.txt" > /dev/null 2>&1 || { echo "guard before"; exit 3; }
[ "$(systemctl is-active "$PROD" || true)" = active ] || { echo "production is not running"; exit 1; }
[ "$(sha "/proc/$(systemctl show -p MainPID --value "$PROD")/exe")" = "$OLD_SHA" ] || { echo "the running binary is not the expected one"; exit 1; }
[ "$(nvidia-smi --query-compute-apps=pid --format=csv,noheader | wc -l)" = 1 ] || { echo "another program uses the GPU"; exit 1; }
[ "${1:-}" = check ] && { echo CHECK_ONLY; exit 0; }
cp -p bin/astral bin/astral.52f00d60; cp -p IDENTITY.json IDENTITY.json.pre-main37-20261229
cp "$NEW" bin/astral.new; chmod 755 bin/astral.new; sync bin/astral.new
start() {
  sudo -n /usr/bin/systemctl start "$PROD"
  for i in $(seq 1 72); do sleep 5; curl -sf -m 3 http://127.0.0.1:18345/ready > /dev/null 2>&1 && { echo "$(date -u +%FT%TZ) production ready after $((i*5)) s"; return 0; }; done
  echo "production not ready after 360 s"; return 1
}
back() {
  trap - ERR; echo "ROLLBACK: $1"; sudo -n /usr/bin/systemctl stop "$PROD" || true
  cp -p bin/astral.52f00d60 bin/astral.new && mv bin/astral.new bin/astral; cp -p IDENTITY.json.pre-main37-20261229 IDENTITY.json
  start || true; echo "production $(systemctl is-active "$PROD"), old version"; echo DEPLOY_ROLLED_BACK; exit 1
}
quiet=0; for i in $(seq 1 120); do
  a=$(stat -c %s "$RL"); b=0; for k in 1 2 3 4 5 6 7 8 9 10 11 12; do sleep 5; u=$(nvidia-smi --query-gpu=utilization.gpu --format=csv,noheader,nounits); [ "$u" -gt 5 ] && b=1; done
  [ "$b" = 0 ] && [ "$(stat -c %s "$RL")" = "$a" ] && { quiet=1; break; }
done
[ "$quiet" = 1 ] || { echo "production was never quiet for 60 s: nothing changed"; rm -f bin/astral.new bin/astral.52f00d60 IDENTITY.json.pre-main37-20261229; exit 1; }
trap 'back "line $LINENO"' ERR
echo "$(date -u +%FT%TZ) stopping production (no request for 60 s)"
sudo -n /usr/bin/systemctl stop "$PROD"
for i in $(seq 1 30); do [ -z "$(nvidia-smi --query-compute-apps=pid --format=csv,noheader)" ] && break; sleep 1; done
[ -z "$(nvidia-smi --query-compute-apps=pid --format=csv,noheader)" ] || back "the GPU is still in use"
echo "$(date -u +%FT%TZ) production stopped"
L0=$(stat -c %s "$SL")
mv bin/astral.new bin/astral; chmod 600 "$RL" || back "log mode"
python3 -IB - "$P" << 'PY' || back "IDENTITY.json not written"
import hashlib, json, os, sys
P = sys.argv[1]; sha = lambda f: hashlib.sha256(open(f, "rb").read()).hexdigest()
old = json.load(open(P + "/IDENTITY.json"))
rb = "cp bin/astral.52f00d60 bin/astral; cp IDENTITY.json.pre-main37-20261229 IDENTITY.json; (restart if running)"
prev = {k: old[k] for k in ("fork", "binary_sha256", "run_sha256")}; prev["rollback"] = rb; prev["previous"] = old["previous"]
new = dict(old)
new.update(source="CodexGame lab v3.0.529 (fixes of PRs #32-#55; gates v3.0.526 and v3.0.528)", fork="lkyprogramer/inkling-4090-engine main 37de801",
           binary_sha256=sha(P + "/bin/astral"), run_sha256=sha(P + "/run.sh"), updated="2026-12-29 (v3.0.529)", env_added="none; the settings are the preset qwen4-rtx4090@1", rollback=rb, previous=prev)
open(P + "/IDENTITY.json.tmp", "w").write(json.dumps(new, indent=1)); os.replace(P + "/IDENTITY.json.tmp", P + "/IDENTITY.json")
PY
start || back "not ready"
MP=$(systemctl show -p MainPID --value "$PROD")
[ "$(sha "/proc/$MP/exe")" = "$NEW_SHA" ] || back "running binary is not the new one"
C=$(tr '\0' ' ' < "/proc/$MP/cmdline"); case "$C" in *"--draft $DRAFT --preset qwen4-rtx4090@1 "*"--port 18345 "*) ;; *) back "command line";; esac
NL=$(tail -c +$((L0 + 1)) "$SL")
for l in 'astral: preset qwen4-rtx4090@1' 'KV pool of 5120 MiB' 'requests take turns' 'in one verify: up to 8 rows' 'drafts are drawn at 0.7 times' 'one for several conversations: true' 'the first of two ends close together is stored'; do
  [ "$(echo "$NL" | grep -c "$l")" = 1 ] || back "server log lacks: $l"
done
curl -s -m 5 http://127.0.0.1:18345/v1/models | grep -q '"max_model_len":206848' || back "context"
echo "running binary $(sha "/proc/$MP/exe" | cut -c1-16); free $(nvidia-smi --query-gpu=memory.free --format=csv,noheader)"
bash "$LAB/pkg/tools/driver_guard.sh" check "$LAB/evidence/driver-baseline.txt" > /dev/null 2>&1 && echo "guard unchanged" || echo "guard rc=3 after"
echo "== rs_prodchk.sh (through nginx; the key is never printed)"; bash "$LAB/scratch/rs/rs_prodchk.sh" || back "requests through nginx"
echo "== p0d_http_check.py on the engine port"; python3 -IB "$LAB/scratch/p0d/p0d_http_check.py" 127.0.0.1 18345 || echo "p0d_http_check rc=$?"
echo "== sec_check.py"; python3 -IB "$LAB/scratch/gov/sec_check.py" 127.0.0.1 18345 || echo "sec_check rc=$?"
echo "== usage_check.py"; python3 -IB "$LAB/scratch/gov/usage_check.py" 127.0.0.1 18345 || back "thinking tokens in the usage"
[ "$(stat -c %a "$RL")" = 600 ] && echo "request log mode 600" || echo "request log mode $(stat -c %a "$RL")"
echo "panic lines since the start: $(tail -c +$((L0 + 1)) "$SL" | grep -c panick || true)"
python3 -IB -c 'import json,sys; d=json.load(open(sys.argv[1])); print("IDENTITY:", d["fork"], d["binary_sha256"][:16], d["updated"])' "$P/IDENTITY.json"
echo "$(date -u +%FT%TZ) checks done"
trap - ERR
echo DEPLOY_DONE
