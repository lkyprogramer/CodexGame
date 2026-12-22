#!/usr/bin/env bash
# Deploy v3.0.493 to ~/qwen4-prod: the fork binary astral-q4-0cbfa6a4 (main 0cbfa6a, pushed: the P0 fixes of v3.0.492); no environment
# change. Gates: p0d_stage1.sh and p0d_http.sh. Waits until the production request log has been idle at least 120 s (up to 15
# minutes), stops production, swaps, starts it, waits for ready and checks the process; then rs_prodchk.sh through nginx and
# p0d_http_check.py on the production port. Backups: bin/astral.b0399f78, run.sh.pre-p0d-20261222, IDENTITY.json.pre-p0d-20261222.
# Rollback: sudo -n /usr/bin/systemctl stop openclaw-qwen38-next.service; cp bin/astral.b0399f78 bin/astral;
#   cp run.sh.pre-p0d-20261222 run.sh; cp IDENTITY.json.pre-p0d-20261222 IDENTITY.json; sudo -n /usr/bin/systemctl start openclaw-qwen38-next.service
# usage (from $LAB): bash scratch/p0d/p0d_deploy.sh > runs/q4/deploy_p0d.txt 2>&1
set -eu
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service; NEW="$LAB/runs/q4/bin/astral-q4-0cbfa6a4"
NEW_SHA=ac2008c6189502f48830f8af7c4239031685dc81fce7368e4aefa2d7af539146; OLD_SHA=be3237625d5e626f2b9c055591ab222200d478c283151e65390b33276c3ffed4
[ "$(tail -1 "$LAB/runs/q4/p0d/score2_verdict.txt")" = "SCORE PASS" ] && grep -q "all steps rc=0: True" "$LAB/runs/q4/p0dhttp/http_sum.txt" && ! grep -q FAIL "$LAB/runs/q4/p0dhttp/http_sum.txt" || { echo "gates not passed"; exit 1; }
cd "$P"
[ "$(sha256sum "$NEW" | cut -d' ' -f1)" = "$NEW_SHA" ] || { echo "new binary sha mismatch"; exit 1; }
[ "$(sha256sum bin/astral | cut -d' ' -f1)" = "$OLD_SHA" ] || { echo "prod binary is not b0399f7"; exit 1; }
bash "$LAB/pkg/tools/driver_guard.sh" check "$LAB/evidence/driver-baseline.txt" > /dev/null 2>&1 || { echo "guard rc=3 before"; exit 3; }
for f in bin/astral.b0399f78 run.sh.pre-p0d-20261222 IDENTITY.json.pre-p0d-20261222; do [ -e "$f" ] && { echo "$f exists"; exit 1; }; done
[ "$(grep -c '^# 2026-12-21 (v3.0.491' run.sh)" = 1 ] || { echo "run.sh not as expected"; exit 1; }
envof() { tr '\0' '\n' < "/proc/$(systemctl show -p MainPID --value $PROD)/environ" | grep '^ASTRAL_' | sort | sha256sum | cut -c1-16; }
E0=$(envof); RL="$P/logs/requests.jsonl"
for _ in $(seq 30); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 30; done
[ "$idle" -ge 120 ] || { echo "request log busy (idle $idle s): not stopping production"; exit 1; }
echo "$(date +%T) request log idle $idle s"
sudo -n /usr/bin/systemctl stop "$PROD"; echo "$(date +%T) production stopped ($(systemctl is-active "$PROD" || true))"
cp -p bin/astral bin/astral.b0399f78; cp -p run.sh run.sh.pre-p0d-20261222; cp -p IDENTITY.json IDENTITY.json.pre-p0d-20261222
cp "$NEW" bin/astral.new && chmod 755 bin/astral.new && mv bin/astral.new bin/astral
python3 -IB - "$P" <<'PY'
import hashlib, json, os, sys
P = sys.argv[1]
s = open(P + "/run.sh").read()
c = "# 2026-12-21 (v3.0.491"
assert s.count(c) == 1
rb = "cp bin/astral.b0399f78 bin/astral; cp run.sh.pre-p0d-20261222 run.sh; cp IDENTITY.json.pre-p0d-20261222 IDENTITY.json"
s = s.replace(c, "# 2026-12-22 (v3.0.493): fork 0cbfa6a binary, no environment change: the P0 fixes of the code review (prefix cache kept at stop\n"
              "# strings, tool calls in a row, queue limit, parking errors, HTTP limits); the same output bits. Rollback: %s; restart.\n" % rb + c, 1)
open(P + "/run.sh.tmp", "w").write(s); os.chmod(P + "/run.sh.tmp", 0o755); os.replace(P + "/run.sh.tmp", P + "/run.sh")
sha = lambda f: hashlib.sha256(open(f, "rb").read()).hexdigest()
old = json.load(open(P + "/IDENTITY.json"))
prev = {k: old[k] for k in ("fork", "binary_sha256", "run_sha256")}
prev["rollback"] = rb + "; (restart if running)"
prev["previous"] = old["previous"]
new = dict(old)
new.pop("env_added", None)
new.update(source="CodexGame lab v3.0.493 (P0 fixes; v3.0.491 environment)", fork="lkyprogramer/inkling-4090-engine main 0cbfa6a",
           binary_sha256=sha(P + "/bin/astral"), run_sha256=sha(P + "/run.sh"), updated="2026-12-22 (v3.0.493, P0 fixes of the code review)",
           rollback=prev["rollback"], previous=prev)
open(P + "/IDENTITY.json.tmp", "w").write(json.dumps(new, indent=1)); os.replace(P + "/IDENTITY.json.tmp", P + "/IDENTITY.json")
print("run.sh", new["run_sha256"][:16], "binary", new["binary_sha256"][:16])
PY
sh -n run.sh
sudo -n /usr/bin/systemctl start "$PROD"
ok=0; for i in $(seq 1 72); do sleep 5; curl -sf -m 3 http://127.0.0.1:18343/ready > /dev/null 2>&1 && { ok=1; echo "$(date +%T) production ready after $((i*5)) s"; break; }; done
[ $ok = 1 ] || echo "production not ready after 360 s"
MP=$(systemctl show -p MainPID --value "$PROD")
echo "production $(systemctl is-active "$PROD"); running binary $(sha256sum "/proc/$MP/exe" | cut -c1-16); ASTRAL_ environment equal to before: $([ "$(envof)" = "$E0" ] && echo true || echo false); free $(nvidia-smi --query-gpu=memory.free --format=csv,noheader)"
bash "$LAB/pkg/tools/driver_guard.sh" check "$LAB/evidence/driver-baseline.txt" > /dev/null 2>&1 && echo "guard unchanged" || echo "guard rc=3 after"
echo "== rs_prodchk.sh (through nginx 127.0.0.1:28343; the key is never printed)"
bash "$LAB/scratch/rs/rs_prodchk.sh" || echo "rs_prodchk rc=$?"
echo "== p0d_http_check.py on 127.0.0.1:18343"
python3 -IB "$LAB/scratch/p0d/p0d_http_check.py" 127.0.0.1 18343 || echo "p0d_http_check rc=$?"
echo DEPLOY_DONE
