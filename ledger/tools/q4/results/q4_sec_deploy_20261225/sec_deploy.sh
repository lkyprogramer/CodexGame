#!/usr/bin/env bash
# Deploy v3.0.514 to ~/qwen4-prod: the fork binary astral-q4-535540a4 (main 535540a, pushed); same run.sh, draft and port. The request log
# becomes readable by its owner only. Gates: v3.0.513. User go 2026-12-25. If a check fails, the old files are put back.
# Rollback: sudo -n /usr/bin/systemctl stop openclaw-qwen38-next.service; cp bin/astral.c0ab882d bin/astral;
#   cp IDENTITY.json.pre-sec-20261225 IDENTITY.json; sudo -n /usr/bin/systemctl start openclaw-qwen38-next.service
# usage (from $LAB): bash scratch/gov/sec_deploy.sh > runs/q4/deploy_sec.txt 2>&1
set -eu
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
export LC_ALL=C
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service; NEW="$LAB/runs/q4/bin/astral-q4-535540a4"; H="$LAB/runs/q4/gov/g7h"
OLD_SHA=c08ddeeb9b0250eb7103ed84240060045abc30cc5293a29dd57ebc9a4edad149; NEW_SHA=b83c1eb03ef42f2bed148c5216c3c92993b8099fc39c73cd443b6366b6af1f35; RUN_SHA=ff3eef3a25ede17098ba7d1efae0d50c3b4f37ad11b93604550108e8bc8c6b1a; DRAFT="$P/draft/dflash2-ft-d2f2892f"
SL="$HOME/strata-0.2.3/run-iq3xxs.out"; RL="$P/logs/requests.jsonl"
sha() { sha256sum "$1" | cut -d' ' -f1; }
cd "$P"
grep -q "$NEW_SHA" "$H/WRAP.txt" && grep -q "http gate rc=0" "$H/WRAP.txt" && ! grep -q FAIL "$H/http_sum.txt" || { echo "HTTP gate not passed"; exit 1; }
[ "$(sha "$NEW")" = "$NEW_SHA" ] && [ "$(sha bin/astral)" = "$OLD_SHA" ] || { echo "a binary is not the expected one"; exit 1; }
[ "$(sha run.sh)" = "$RUN_SHA" ] || { echo "run.sh is not the expected one"; exit 1; }
for f in bin/astral.c0ab882d IDENTITY.json.pre-sec-20261225; do [ -e "$f" ] && { echo "$f exists"; exit 1; }; done
D=$(diff <(bin/astral settings qwen4-rtx4090@1) <("$NEW" settings qwen4-rtx4090@1)) || { echo "the preset differs: $D"; exit 1; }
echo "preset the same in both binaries"
bash "$LAB/pkg/tools/driver_guard.sh" check "$LAB/evidence/driver-baseline.txt" > /dev/null 2>&1 || { echo "guard before"; exit 3; }
[ "${1:-}" = check ] && { echo CHECK_ONLY; exit 0; }
cp -p bin/astral bin/astral.c0ab882d; cp -p IDENTITY.json IDENTITY.json.pre-sec-20261225
cp "$NEW" bin/astral.new; chmod 755 bin/astral.new; sync bin/astral.new
start() {
  sudo -n /usr/bin/systemctl start "$PROD"
  for i in $(seq 1 72); do sleep 5; curl -sf -m 3 http://127.0.0.1:18345/ready > /dev/null 2>&1 && { echo "$(date -u +%FT%TZ) production ready after $((i*5)) s"; return 0; }; done
  echo "production not ready after 360 s"; return 1
}
back() {
  echo "ROLLBACK: $1"; sudo -n /usr/bin/systemctl stop "$PROD" || true
  cp -p bin/astral.c0ab882d bin/astral.new && mv bin/astral.new bin/astral; cp -p IDENTITY.json.pre-sec-20261225 IDENTITY.json
  start || true; echo "production $(systemctl is-active "$PROD"), old version"; echo DEPLOY_ROLLED_BACK; exit 1
}
for _ in $(seq 16); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 30; done
[ "$idle" -ge 120 ] || { rm -f bin/astral.new bin/astral.c0ab882d IDENTITY.json.pre-sec-20261225; echo "request log busy: production not stopped, nothing changed"; exit 1; }
echo "$(date -u +%FT%TZ) request log idle $idle s"; sudo -n /usr/bin/systemctl stop "$PROD"; echo "$(date -u +%FT%TZ) production stopped"
L0=$(stat -c %s "$SL")
mv bin/astral.new bin/astral; chmod 600 "$RL" || back "log mode"
python3 -IB - "$P" << 'PY' || back "IDENTITY.json not written"
import hashlib, json, os, sys
P = sys.argv[1]; sha = lambda f: hashlib.sha256(open(f, "rb").read()).hexdigest()
old = json.load(open(P + "/IDENTITY.json"))
rb = "cp bin/astral.c0ab882d bin/astral; cp IDENTITY.json.pre-sec-20261225 IDENTITY.json; (restart if running)"
prev = {k: old[k] for k in ("fork", "binary_sha256", "run_sha256")}; prev["rollback"] = rb; prev["previous"] = old["previous"]
new = dict(old)
new.update(source="CodexGame lab v3.0.514 (rest of the security scan; gates v3.0.513)", fork="lkyprogramer/inkling-4090-engine main 535540a",
           binary_sha256=sha(P + "/bin/astral"), run_sha256=sha(P + "/run.sh"), updated="2026-12-25 (v3.0.514)", env_added="none; the settings are the preset qwen4-rtx4090@1", rollback=rb, previous=prev)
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
[ "$(stat -c %a "$RL")" = 600 ] && echo "request log mode 600" || echo "request log mode $(stat -c %a "$RL")"
echo "panic lines since the start: $(tail -c +$((L0 + 1)) "$SL" | grep -c panick || true)"
echo DEPLOY_DONE