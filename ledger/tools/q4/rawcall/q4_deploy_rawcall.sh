#!/usr/bin/env bash
# Deploy v3.0.485 (raw tool calls) to ~/qwen4-prod: the fork binary astral-q4-11f28ca7 (main 11f28ca, the pushed commit): Qwen4 tool calls
# that do not parse go to the client with their raw text as arguments (pi and Codex report the error to the model) instead of the
# request failing with invalid_tool_call. No environment change; run.sh gets a comment line only. HTTP gate: q4_rawcall_http.sh.
# Waits until the production request log has been idle at least 120 s (up to 15 minutes), stops production, swaps, starts it,
# waits for ready; then rs_prodchk.sh through nginx. Backups: bin/astral.9f075d42, run.sh.pre-raw-20261220, IDENTITY.json.pre-raw-20261220.
# Rollback: sudo -n /usr/bin/systemctl stop openclaw-qwen38-next.service; cp bin/astral.9f075d42 bin/astral;
#   cp run.sh.pre-raw-20261220 run.sh; cp IDENTITY.json.pre-raw-20261220 IDENTITY.json; sudo -n /usr/bin/systemctl start openclaw-qwen38-next.service
# usage (from $LAB): bash scratch/rawcall/q4_deploy_rawcall.sh <pushed fork commit> > runs/q4/deploy_rawcall.txt 2>&1
set -eu
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
FORK=${1:?pushed fork commit}
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service
NEW="$LAB/runs/q4/bin/astral-q4-11f28ca7"
NEW_SHA=35816a6553e9f6fbcaaa9ef48ce3eadcea68a451a3b89386d68d3665fff43ee5; OLD_SHA=b68e685583c2206c5952e8920ae4a03a2d63e8a456133ad4951531fc1ce914ef
cd "$P"
[ "$(sha256sum "$NEW" | cut -d' ' -f1)" = "$NEW_SHA" ] || { echo "new binary sha mismatch"; exit 1; }
bash "$LAB/pkg/tools/driver_guard.sh" check "$LAB/evidence/driver-baseline.txt" > /dev/null 2>&1 || { echo "guard rc=3 before"; exit 3; }
[ "$(sha256sum bin/astral | cut -d' ' -f1)" = "$OLD_SHA" ] || { echo "prod binary is not 9f075d4"; exit 1; }
for f in bin/astral.9f075d42 run.sh.pre-raw-20261220 IDENTITY.json.pre-raw-20261220; do [ -e "$f" ] && { echo "$f exists"; exit 1; }; done
RL="$P/logs/requests.jsonl"
for _ in $(seq 30); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 30; done
[ "$idle" -ge 120 ] || { echo "request log busy (idle $idle s): not stopping production"; exit 1; }
echo "$(date +%T) request log idle ${idle}s"
sudo -n /usr/bin/systemctl stop "$PROD"; echo "$(date +%T) production stopped ($(systemctl is-active "$PROD" || true))"
cp -p bin/astral bin/astral.9f075d42; cp -p run.sh run.sh.pre-raw-20261220; cp -p IDENTITY.json IDENTITY.json.pre-raw-20261220
cp "$NEW" bin/astral.new && chmod 755 bin/astral.new && mv bin/astral.new bin/astral
python3 -IB - "$P" "$FORK" <<'PY'
import hashlib, json, os, sys
P, fork = sys.argv[1], sys.argv[2]
s = open(P + "/run.sh").read()
c = "# 2026-12-19 (v3.0.479, V1 GO v3.0.478):"
assert s.count(c) == 1
s = s.replace(c, "# 2026-12-20 (v3.0.485): fork %s binary, no environment change: Qwen4 tool calls that do not parse go to the client raw\n"
              "# (pi / Codex report the error to the model) instead of failing the request (invalid_tool_call).\n"
              "# Rollback: cp bin/astral.9f075d42 bin/astral; cp run.sh.pre-raw-20261220 run.sh; cp IDENTITY.json.pre-raw-20261220 IDENTITY.json; restart.\n" % fork[:7] + c, 1)
open(P + "/run.sh.tmp", "w").write(s); os.chmod(P + "/run.sh.tmp", 0o755); os.replace(P + "/run.sh.tmp", P + "/run.sh")
sha = lambda f: hashlib.sha256(open(f, "rb").read()).hexdigest()
old = json.load(open(P + "/IDENTITY.json"))
prev = {k: old[k] for k in ("fork", "binary_sha256", "run_sha256")}
prev["rollback"] = "cp bin/astral.9f075d42 bin/astral; cp run.sh.pre-raw-20261220 run.sh; cp IDENTITY.json.pre-raw-20261220 IDENTITY.json; (restart if running)"
prev["previous"] = old["previous"]
new = dict(old)
new.update(source="CodexGame lab v3.0.485 (v3.0.479 + raw tool calls)",
           fork="lkyprogramer/inkling-4090-engine main %s" % fork[:7],
           binary_sha256=sha(P + "/bin/astral"), run_sha256=sha(P + "/run.sh"), updated="2026-12-20 (v3.0.485, tool calls that do not parse go to the client raw)",
           rollback=prev["rollback"], previous=prev)
new.pop("env_added", None)
open(P + "/IDENTITY.json.tmp", "w").write(json.dumps(new, indent=1)); os.replace(P + "/IDENTITY.json.tmp", P + "/IDENTITY.json")
print("run.sh", new["run_sha256"][:16], "binary", new["binary_sha256"][:16])
PY
sh -n run.sh
sudo -n /usr/bin/systemctl start "$PROD"
ok=0; for i in $(seq 1 72); do sleep 5; curl -sf -m 3 http://127.0.0.1:18343/ready > /dev/null 2>&1 && { ok=1; echo "$(date +%T) production ready after $((i*5)) s"; break; }; done
[ $ok = 1 ] || echo "production not ready after 360 s"
echo "production $(systemctl is-active "$PROD")"
MP=$(systemctl show -p MainPID --value "$PROD")
echo "main pid runs bin/astral: $(tr '\0' ' ' < /proc/$MP/cmdline | grep -c "$P/bin/astral" || true); ASTRAL_Q4_Q6MMA_PIPE=1 in its environment: $(tr '\0' '\n' < /proc/$MP/environ | grep -c '^ASTRAL_Q4_Q6MMA_PIPE=1$' || true); ASTRAL_ variables: $(tr '\0' '\n' < /proc/$MP/environ | grep -c '^ASTRAL_' || true)"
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
