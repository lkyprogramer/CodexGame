#!/usr/bin/env bash
# Deploy v3.0.491 (S4-a) to ~/qwen4-prod: the fork binary astral-q4-b0399f78 (main b0399f7, the pushed commit) and a new line
# export ASTRAL_Q4_SAMPLE_SEL=1 after ASTRAL_Q4_Q6MMA_PIPE=1 (sampling candidates and the top_k narrowing found on the device in one host
# round trip; the same output bits). Gates: q4_s4a_490_gate.sh + s4a_stage1.sh (v3.0.490) and the HTTP gate q4_s4a_http.sh.
# Waits until the production request log has been idle at least 120 s (up to 15 minutes), stops production, swaps, starts it,
# waits for ready and checks the server's environment; then rs_prodchk.sh through nginx. Backups: bin/astral.11f28ca7,
# run.sh.pre-s4a-20261221, IDENTITY.json.pre-s4a-20261221.
# Rollback: sudo -n /usr/bin/systemctl stop openclaw-qwen38-next.service; cp bin/astral.11f28ca7 bin/astral;
#   cp run.sh.pre-s4a-20261221 run.sh; cp IDENTITY.json.pre-s4a-20261221 IDENTITY.json; sudo -n /usr/bin/systemctl start openclaw-qwen38-next.service
# (the switch off alone, binary kept: remove the ASTRAL_Q4_SAMPLE_SEL=1 line and restart.)
# usage (from $LAB): bash scratch/s4a/q4_deploy_s4a.sh <pushed fork commit> > runs/q4/deploy_s4a.txt 2>&1
set -eu
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
FORK=${1:?pushed fork commit}
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service
NEW="$LAB/runs/q4/bin/astral-q4-b0399f78"
NEW_SHA=be3237625d5e626f2b9c055591ab222200d478c283151e65390b33276c3ffed4; OLD_SHA=35816a6553e9f6fbcaaa9ef48ce3eadcea68a451a3b89386d68d3665fff43ee5
cd "$P"
[ "$(sha256sum "$NEW" | cut -d' ' -f1)" = "$NEW_SHA" ] || { echo "new binary sha mismatch"; exit 1; }
bash "$LAB/pkg/tools/driver_guard.sh" check "$LAB/evidence/driver-baseline.txt" > /dev/null 2>&1 || { echo "guard rc=3 before"; exit 3; }
[ "$(sha256sum bin/astral | cut -d' ' -f1)" = "$OLD_SHA" ] || { echo "prod binary is not 11f28ca"; exit 1; }
for f in bin/astral.11f28ca7 run.sh.pre-s4a-20261221 IDENTITY.json.pre-s4a-20261221; do [ -e "$f" ] && { echo "$f exists"; exit 1; }; done
[ "$(grep -c '^export ASTRAL_Q4_Q6MMA_PIPE=1$' run.sh)" = 1 ] && ! grep -q ASTRAL_Q4_SAMPLE_SEL run.sh || { echo "run.sh not as expected"; exit 1; }
RL="$P/logs/requests.jsonl"
for _ in $(seq 30); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 30; done
[ "$idle" -ge 120 ] || { echo "request log busy (idle $idle s): not stopping production"; exit 1; }
echo "$(date +%T) request log idle ${idle}s"
sudo -n /usr/bin/systemctl stop "$PROD"; echo "$(date +%T) production stopped ($(systemctl is-active "$PROD" || true))"
cp -p bin/astral bin/astral.11f28ca7; cp -p run.sh run.sh.pre-s4a-20261221; cp -p IDENTITY.json IDENTITY.json.pre-s4a-20261221
cp "$NEW" bin/astral.new && chmod 755 bin/astral.new && mv bin/astral.new bin/astral
python3 -IB - "$P" "$FORK" <<'PY'
import hashlib, json, os, sys
P, fork = sys.argv[1], sys.argv[2]
s = open(P + "/run.sh").read()
anchor = "export ASTRAL_Q4_Q6MMA_PIPE=1\n"
assert s.count(anchor) == 1 and "ASTRAL_Q4_SAMPLE_SEL" not in s
s = s.replace(anchor, anchor + "export ASTRAL_Q4_SAMPLE_SEL=1\n")
c = "# 2026-12-20 (v3.0.485):"
assert s.count(c) == 1
s = s.replace(c, "# 2026-12-21 (v3.0.491, S4-a gate v3.0.490): fork %s + ASTRAL_Q4_SAMPLE_SEL=1 (sampling candidates and the top_k narrowing\n"
              "# found on the device in one host round trip; the same output bits; a sampled speculative round about 2%% faster).\n"
              "# Rollback: cp bin/astral.11f28ca7 bin/astral; cp run.sh.pre-s4a-20261221 run.sh; cp IDENTITY.json.pre-s4a-20261221 IDENTITY.json; restart.\n" % fork[:7] + c, 1)
open(P + "/run.sh.tmp", "w").write(s); os.chmod(P + "/run.sh.tmp", 0o755); os.replace(P + "/run.sh.tmp", P + "/run.sh")
sha = lambda f: hashlib.sha256(open(f, "rb").read()).hexdigest()
old = json.load(open(P + "/IDENTITY.json"))
prev = {k: old[k] for k in ("fork", "binary_sha256", "run_sha256")}
prev["rollback"] = "cp bin/astral.11f28ca7 bin/astral; cp run.sh.pre-s4a-20261221 run.sh; cp IDENTITY.json.pre-s4a-20261221 IDENTITY.json; (restart if running)"
prev["previous"] = old["previous"]
new = dict(old)
new.update(source="CodexGame lab v3.0.491 (S4-a; v3.0.485 + ASTRAL_Q4_SAMPLE_SEL=1)",
           fork="lkyprogramer/inkling-4090-engine main %s" % fork[:7],
           binary_sha256=sha(P + "/bin/astral"), run_sha256=sha(P + "/run.sh"), updated="2026-12-21 (v3.0.491, S4-a device-side sampling candidates)",
           env_added="ASTRAL_Q4_SAMPLE_SEL=1 (own export line after ASTRAL_Q4_Q6MMA_PIPE=1)", rollback=prev["rollback"], previous=prev)
open(P + "/IDENTITY.json.tmp", "w").write(json.dumps(new, indent=1)); os.replace(P + "/IDENTITY.json.tmp", P + "/IDENTITY.json")
print("run.sh", new["run_sha256"][:16], "binary", new["binary_sha256"][:16])
PY
sh -n run.sh
sudo -n /usr/bin/systemctl start "$PROD"
ok=0; for i in $(seq 1 72); do sleep 5; curl -sf -m 3 http://127.0.0.1:18343/ready > /dev/null 2>&1 && { ok=1; echo "$(date +%T) production ready after $((i*5)) s"; break; }; done
[ $ok = 1 ] || echo "production not ready after 360 s"
echo "production $(systemctl is-active "$PROD")"
MP=$(systemctl show -p MainPID --value "$PROD")
echo "main pid runs bin/astral: $(tr '\0' ' ' < /proc/$MP/cmdline | grep -c "$P/bin/astral" || true); ASTRAL_Q4_Q6MMA_PIPE=1 in its environment: $(tr '\0' '\n' < /proc/$MP/environ | grep -c '^ASTRAL_Q4_Q6MMA_PIPE=1$' || true); ASTRAL_Q4_SAMPLE_SEL=1: $(tr '\0' '\n' < /proc/$MP/environ | grep -c '^ASTRAL_Q4_SAMPLE_SEL=1$' || true); ASTRAL_ variables: $(tr '\0' '\n' < /proc/$MP/environ | grep -c '^ASTRAL_' || true)"
bash "$LAB/pkg/tools/driver_guard.sh" check "$LAB/evidence/driver-baseline.txt" > /dev/null 2>&1 && echo "guard unchanged" || echo "guard rc=3 after"
LOG=$P/logs/requests.jsonl; n0=$(wc -l < "$LOG")
echo "== rs_prodchk.sh (through nginx 127.0.0.1:28343; the key is never printed)"
bash "$LAB/scratch/rs/rs_prodchk.sh" || echo "rs_prodchk rc=$?"
echo "== the check requests in the production request log (counts and timings only)"
tail -n +$((n0+1)) "$LOG" | python3 -IB -c '
import json, sys
for l in sys.stdin:
    x = json.loads(l); d = x.get("data") or {}
    if x["event"] == "request_end":
        r = d.get("rounds") or 0; t = len(d.get("tokens") or [])
        print("  %s mode %s finish %s tokens %d rounds %d decode_ms %s think_budget %s" % (x["request_id"].split("_")[0].split("-")[0], d.get("mode"), d.get("finish"), t, r, d.get("decode_ms"), d.get("think_budget")))
'
echo DEPLOY_DONE
