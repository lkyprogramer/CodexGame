#!/usr/bin/env bash
# Deploy v3.0.500 to ~/qwen4-prod: the fork binary astral-q4-a6c44d51 (main a6c44d5, pushed), the KV-3 switches (merged verify rows, a
# verify that leaves its state to the next one, drawn drafts) and the fine-tuned draft in draft/dflash2-ft-0bcffd1d (gates of v3.0.499
# and the real-client HTTP gate http3). User go 2026-12-23. Waits until the production request log has been idle at least 120 s, stops
# production, swaps, starts it, waits for ready and checks the process: binary, draft directory, environment (the old one plus the seven
# switches), the lines of the server log. If one of these fails, the old files are put back and production is started again. Then
# rs_prodchk.sh through nginx and p0d_http_check.py on the engine port. Any FAIL of the gates stops this script.
# Backups: bin/astral.2a2e3318, run.sh.pre-kv3-20261223, IDENTITY.json.pre-kv3-20261223 (run.sh names the draft, so it brings the old one back).
# Rollback: sudo -n /usr/bin/systemctl stop openclaw-qwen38-next.service; cp bin/astral.2a2e3318 bin/astral;
#   cp run.sh.pre-kv3-20261223 run.sh; cp IDENTITY.json.pre-kv3-20261223 IDENTITY.json; sudo -n /usr/bin/systemctl start openclaw-qwen38-next.service
# usage (from $LAB): bash scratch/kv3/kv3_deploy.sh > runs/q4/deploy_kv3.txt 2>&1
set -eu
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service; NEW="$LAB/runs/q4/bin/astral-q4-a6c44d51"; G="$LAB/runs/q4/kv3"
NEW_SHA=688e54da3b0fa7891f6509c7c2d8b90993afeb433979eeff18102935fe7b3d84; OLD_SHA=7592dd013211976ecaab4adae514e9a14c5c1a5b8ae5e47bc88dd4d93fc9fcaf
DRAFT="$P/draft/dflash2-ft-0bcffd1d"; DRAFT_SHA=0bcffd1d1d144985031cfaf9a5f990662323d6870938683265da1635ca1a571b
SW="ASTRAL_Q4_CAND_AHEAD=1 ASTRAL_Q4_DRAFT_TEMP=0.7 ASTRAL_Q4_LAZY=1 ASTRAL_Q4_LAZY_DRAFT=1 ASTRAL_Q4_MERGE=8 ASTRAL_Q4_ROW_MAP=1 ASTRAL_Q4_SPEC_SAMPLE_LEAD=0"
SL="$HOME/strata-0.2.3/run-iq3xxs.out"   # the unit's output file
grep -q "selftest rc=0 876 / 876" "$G/g1/STATUS" && grep -q "S1 vs S requests 102, same deltas 102, differing \[\]" "$G/g1/STATUS" && grep -q "D check 12 PASS 0 FAIL" "$G/g1/STATUS" && grep -q "M check 12 PASS 0 FAIL" "$G/g1/STATUS" && grep -q "$NEW_SHA" "$G/http3/WRAP.txt" && grep -q "$DRAFT_SHA" "$G/http3/WRAP.txt" && grep -q "all steps rc=0: True" "$G/http3/http_sum.txt" || { echo "gates not passed"; exit 1; }
[ "$(cat "$G/http3/http_sum.txt" "$G/http3/steps.txt" | grep -c FAIL || true)" = 0 ] || { echo "a gate has a FAIL"; exit 1; }
cd "$P"
[ "$(sha256sum "$NEW" | cut -d' ' -f1)" = "$NEW_SHA" ] || { echo "new binary sha mismatch"; exit 1; }
[ "$(sha256sum "$DRAFT/model.safetensors" | cut -d' ' -f1)" = "$DRAFT_SHA" ] && [ -s "$DRAFT/config.json" ] || { echo "draft mismatch"; exit 1; }
[ "$(sha256sum bin/astral | cut -d' ' -f1)" = "$OLD_SHA" ] || { echo "prod binary is not 2a2e331"; exit 1; }
bash "$LAB/pkg/tools/driver_guard.sh" check "$LAB/evidence/driver-baseline.txt" > /dev/null 2>&1 || { echo "guard rc=3 before"; exit 3; }
for f in bin/astral.2a2e3318 run.sh.pre-kv3-20261223 IDENTITY.json.pre-kv3-20261223; do [ -e "$f" ] && { echo "$f exists"; exit 1; }; done
[ "$(grep -c '^# 2026-12-22 (v3.0.498' run.sh)" = 1 ] && [ "$(grep -c '^export ASTRAL_Q4_SESSIONS=4$' run.sh)" = 1 ] && [ "$(grep -c '^D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"$' run.sh)" = 1 ] && ! grep -qE 'Q4_LAZY|Q4_MERGE|DRAFT_TEMP' run.sh || { echo "run.sh not as expected"; exit 1; }
envof() { tr '\0' '\n' < "/proc/$(systemctl show -p MainPID --value $PROD)/environ" | grep '^ASTRAL_' | sort; }
E0=$(envof); RL="$P/logs/requests.jsonl"
for _ in $(seq 30); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 30; done
[ "$idle" -ge 120 ] || { echo "request log busy (idle $idle s): not stopping production"; exit 1; }
echo "$(date +%T) request log idle $idle s"
cp -p bin/astral bin/astral.2a2e3318; cp -p run.sh run.sh.pre-kv3-20261223; cp -p IDENTITY.json IDENTITY.json.pre-kv3-20261223
cp "$NEW" bin/astral.new; chmod 755 bin/astral.new
start() {
  sudo -n /usr/bin/systemctl start "$PROD"
  for i in $(seq 1 72); do sleep 5; curl -sf -m 3 http://127.0.0.1:18345/ready > /dev/null 2>&1 && { echo "$(date +%T) production ready after $((i*5)) s"; return 0; }; done
  echo "production not ready after 360 s"; return 1
}
back() {
  echo "ROLLBACK: $1"; sudo -n /usr/bin/systemctl stop "$PROD" || true
  cp -p bin/astral.2a2e3318 bin/astral.new && mv bin/astral.new bin/astral; cp -p run.sh.pre-kv3-20261223 run.sh; cp -p IDENTITY.json.pre-kv3-20261223 IDENTITY.json
  start || true; echo "production $(systemctl is-active "$PROD"), old version"; echo DEPLOY_ROLLED_BACK; exit 1
}
sudo -n /usr/bin/systemctl stop "$PROD"; echo "$(date +%T) production stopped ($(systemctl is-active "$PROD" || true))"
L0=$(stat -c %s "$SL")
mv bin/astral.new bin/astral
python3 -IB - "$P" "$SW" "$DRAFT_SHA" <<'PY' || back "run.sh / IDENTITY.json not written"
import hashlib, json, os, sys
P, SW, DS = sys.argv[1:]
s = open(P + "/run.sh").read()
c, e = "# 2026-12-22 (v3.0.498", "export ASTRAL_Q4_SESSIONS=4\n"
d = 'D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"\n'
assert s.count(c) == 1 and s.count(e) == 1 and s.count(d) == 1
rb = "cp bin/astral.2a2e3318 bin/astral; cp run.sh.pre-kv3-20261223 run.sh; cp IDENTITY.json.pre-kv3-20261223 IDENTITY.json"
s = s.replace(c, "# 2026-12-23 (v3.0.500, KV-3 gate v3.0.499): fork a6c44d5 + merged verify rows of several requests (LAZY, MERGE=8, LAZY_DRAFT,\n"
              "# CAND_AHEAD, ROW_MAP), drafts drawn at 0.7 x the temperature, no sampling lead, and the draft fine-tuned on own traffic\n"
              "# (draft/dflash2-ft-0bcffd1d; private, not to be published). Rollback: %s; restart.\n" % rb + c, 1)
s = s.replace(e, e + "".join("export %s\n" % x for x in SW.split()), 1)
s = s.replace(d, 'D="$P/draft/dflash2-ft-0bcffd1d"\n', 1)
open(P + "/run.sh.tmp", "w").write(s); os.chmod(P + "/run.sh.tmp", 0o755); os.replace(P + "/run.sh.tmp", P + "/run.sh")
sha = lambda f: hashlib.sha256(open(f, "rb").read()).hexdigest()
old = json.load(open(P + "/IDENTITY.json"))
prev = {k: old[k] for k in ("fork", "binary_sha256", "run_sha256")}
prev["rollback"] = rb + "; (restart if running)"
prev["previous"] = old["previous"]
new = dict(old)
new.update(source="CodexGame lab v3.0.500 (merged rows, drawn drafts, fine-tuned draft; gate v3.0.499)", fork="lkyprogramer/inkling-4090-engine main a6c44d5",
           binary_sha256=sha(P + "/bin/astral"), run_sha256=sha(P + "/run.sh"), updated="2026-12-23 (v3.0.500)",
           env_added=SW, draft="draft/dflash2-ft-0bcffd1d", draft_sha256=DS, rollback=prev["rollback"], previous=prev)
open(P + "/IDENTITY.json.tmp", "w").write(json.dumps(new, indent=1)); os.replace(P + "/IDENTITY.json.tmp", P + "/IDENTITY.json")
print("run.sh", new["run_sha256"][:16], "binary", new["binary_sha256"][:16], "draft", DS[:16])
PY
sh -n run.sh || back "run.sh does not parse"
start || back "not ready"
MP=$(systemctl show -p MainPID --value "$PROD")
[ "$(sha256sum "/proc/$MP/exe" | cut -d' ' -f1)" = "$NEW_SHA" ] || back "running binary is not the new one"
tr '\0' '\n' < "/proc/$MP/cmdline" | grep -A1 -x -e --draft | tail -1 | grep -qxF "$DRAFT" || back "not running with the new draft"
D=$(diff <(echo "$E0") <(envof) | grep '^[<>]' || true)
[ "$D" = "$(printf '> %s\n' $SW)" ] || back "environment differs by more than the switches"
NL=$(tail -c +$((L0 + 1)) "$SL")
for l in 'KV pool of 5120 MiB' 'requests take turns' 'in one verify: up to 8 rows' 'drafts are drawn at 0.7 times' 'one for several conversations: true'; do
  [ "$(echo "$NL" | grep -c "$l")" = 1 ] || back "server log lacks: $l"
done
echo "production $(systemctl is-active "$PROD"); running binary $(sha256sum "/proc/$MP/exe" | cut -c1-16); draft ${DRAFT#$P/}; environment: the old one and $SW; free $(nvidia-smi --query-gpu=memory.free --format=csv,noheader)"
bash "$LAB/pkg/tools/driver_guard.sh" check "$LAB/evidence/driver-baseline.txt" > /dev/null 2>&1 && echo "guard unchanged" || echo "guard rc=3 after"
echo "== rs_prodchk.sh (through nginx 127.0.0.1:28343; the key is never printed)"
bash "$LAB/scratch/rs/rs_prodchk.sh" || echo "rs_prodchk rc=$?"
echo "== p0d_http_check.py on the engine port 18345"
python3 -IB "$LAB/scratch/p0d/p0d_http_check.py" 127.0.0.1 18345 || echo "p0d_http_check rc=$?"
echo "panic lines since the start: $(tail -c +$((L0 + 1)) "$SL" | grep -c panick || true); free $(nvidia-smi --query-gpu=memory.free --format=csv,noheader)"
echo DEPLOY_DONE
