#!/usr/bin/env bash
# Deploy v3.0.464 (default sampling for chat requests) to ~/qwen4-prod: the fork binary astral-q4-549a92a9 (q4-m0 549a92a, the
# pushed commit) and, on run.sh's PARK line, ASTRAL_Q4_DEFAULT_SAMPLING=1 (a chat request's absent temperature / top_p / top_k
# take the release's 1.0 / 0.95 / 20, as /v1/responses already did; an explicit temperature 0 stays greedy). Gates: q4_ds_gate.sh
# and the HTTP gate q4_sched_http.sh with PI_WRAP=pi-pa (pi sending no sampling fields), v3.0.464. Stops production, swaps,
# starts it, waits for ready and checks the server's environment; then rs_prodchk.sh through nginx and the sampling the check
# requests got. Backups: bin/astral.af9f7a0e, run.sh.pre-ds-20261218, IDENTITY.json.pre-ds-20261218.
# Rollback: sudo -n /usr/bin/systemctl stop openclaw-qwen38-next.service; cp bin/astral.af9f7a0e bin/astral;
#   cp run.sh.pre-ds-20261218 run.sh; cp IDENTITY.json.pre-ds-20261218 IDENTITY.json; sudo -n /usr/bin/systemctl start openclaw-qwen38-next.service
# (the default off alone, binary kept: remove ASTRAL_Q4_DEFAULT_SAMPLING=1 from the PARK line and restart.)
# usage (from $LAB): bash scratch/ds/q4_deploy_ds.sh <pushed fork commit> > runs/q4/deploy_ds.txt 2>&1
set -eu
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
FORK=${1:?pushed fork commit}
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service
NEW="$LAB/runs/q4/bin/astral-q4-549a92a9"
NEW_SHA=e47e79b370cef57a9ca27bd9e35c00d24f846b3c8ac2274c0cb7a8e6b93d872f; OLD_SHA=a8d44c09f90e2fbf73bc3106de6a0caaff18904c9844de036dde4c2c41282fb1
cd "$P"
[ "$(sha256sum "$NEW" | cut -d' ' -f1)" = "$NEW_SHA" ] || { echo "new binary sha mismatch"; exit 1; }
bash "$LAB/pkg/tools/driver_guard.sh" check "$LAB/evidence/driver-baseline.txt" > /dev/null 2>&1 || { echo "guard rc=3 before"; exit 3; }
[ "$(sha256sum bin/astral | cut -d' ' -f1)" = "$OLD_SHA" ] || { echo "prod binary is not 42ae1d4 (af9f7a0e)"; exit 1; }
for f in bin/astral.af9f7a0e run.sh.pre-ds-20261218 IDENTITY.json.pre-ds-20261218; do [ -e "$f" ] && { echo "$f exists"; exit 1; }; done
[ "$(grep -c '^export ASTRAL_Q4_PARK=3400 ASTRAL_Q4_HOST_PARK=30720 ASTRAL_Q4_DROP_LOAD_CACHE=1 ASTRAL_SCHED=1 ASTRAL_Q4_PREFIX_POOL=12 ASTRAL_CLAMP_MAX_TOKENS=1$' run.sh)" = 1 ] || { echo "run.sh PARK line not as expected"; exit 1; }
sudo -n /usr/bin/systemctl stop "$PROD"; echo "$(date +%T) production stopped ($(systemctl is-active "$PROD" || true))"
cp -p bin/astral bin/astral.af9f7a0e; cp -p run.sh run.sh.pre-ds-20261218; cp -p IDENTITY.json IDENTITY.json.pre-ds-20261218
cp "$NEW" bin/astral.new && chmod 755 bin/astral.new && mv bin/astral.new bin/astral
python3 -IB - "$P" "$FORK" <<'PY'
import hashlib, json, os, sys
P, fork = sys.argv[1], sys.argv[2]
s = open(P + "/run.sh").read()
anchor = "export ASTRAL_Q4_PARK=3400 ASTRAL_Q4_HOST_PARK=30720 ASTRAL_Q4_DROP_LOAD_CACHE=1 ASTRAL_SCHED=1 ASTRAL_Q4_PREFIX_POOL=12 ASTRAL_CLAMP_MAX_TOKENS=1\n"
assert s.count(anchor) == 1 and "ASTRAL_Q4_DEFAULT_SAMPLING" not in s
s = s.replace(anchor, "export ASTRAL_Q4_PARK=3400 ASTRAL_Q4_HOST_PARK=30720 ASTRAL_Q4_DROP_LOAD_CACHE=1 ASTRAL_SCHED=1 ASTRAL_Q4_PREFIX_POOL=12 ASTRAL_Q4_DEFAULT_SAMPLING=1 ASTRAL_CLAMP_MAX_TOKENS=1\n")
c = "# 2026-12-17 (v3.0.463, Q4-26 shared prefix pool):"
assert s.count(c) == 1
s = s.replace(c, "# 2026-12-18 (v3.0.464, default sampling): fork %s + ASTRAL_Q4_DEFAULT_SAMPLING=1 (a chat request's absent temperature,\n"
              "# top_p and top_k take the release's 1.0 / 0.95 / 20; an explicit temperature 0 stays greedy).\n"
              "# Rollback: cp bin/astral.af9f7a0e bin/astral; cp run.sh.pre-ds-20261218 run.sh; cp IDENTITY.json.pre-ds-20261218 IDENTITY.json; restart.\n" % fork[:7] + c, 1)
open(P + "/run.sh.tmp", "w").write(s); os.chmod(P + "/run.sh.tmp", 0o755); os.replace(P + "/run.sh.tmp", P + "/run.sh")
sha = lambda f: hashlib.sha256(open(f, "rb").read()).hexdigest()
old = json.load(open(P + "/IDENTITY.json"))
prev = {k: old[k] for k in ("fork", "binary_sha256", "run_sha256")}
prev["rollback"] = "cp bin/astral.af9f7a0e bin/astral; cp run.sh.pre-ds-20261218 run.sh; cp IDENTITY.json.pre-ds-20261218 IDENTITY.json; (restart if running)"
prev["previous"] = old["previous"]
new = dict(old)
new.update(source="CodexGame lab v3.0.464 (default sampling for chat requests; v3.0.463 + ASTRAL_Q4_DEFAULT_SAMPLING=1)",
           fork="lkyprogramer/inkling-4090-engine q4-m0 %s" % fork[:7],
           binary_sha256=sha(P + "/bin/astral"), run_sha256=sha(P + "/run.sh"), updated="2026-12-18 (v3.0.464, default sampling)",
           env_added="ASTRAL_Q4_DEFAULT_SAMPLING=1 (on the ASTRAL_Q4_PARK line)", previous=prev)
open(P + "/IDENTITY.json.tmp", "w").write(json.dumps(new, indent=1)); os.replace(P + "/IDENTITY.json.tmp", P + "/IDENTITY.json")
print("run.sh", new["run_sha256"][:16], "binary", new["binary_sha256"][:16])
PY
sh -n run.sh
sudo -n /usr/bin/systemctl start "$PROD"
ok=0; for i in $(seq 1 72); do sleep 5; curl -sf -m 3 http://127.0.0.1:18343/ready > /dev/null 2>&1 && { ok=1; echo "$(date +%T) production ready after $((i*5)) s"; break; }; done
[ $ok = 1 ] || echo "production not ready after 360 s"
echo "production $(systemctl is-active "$PROD")"
MP=$(systemctl show -p MainPID --value "$PROD")
echo "main pid runs bin/astral: $(tr '\0' ' ' < /proc/$MP/cmdline | grep -c "$P/bin/astral" || true); ASTRAL_Q4_DEFAULT_SAMPLING=1 in its environment: $(tr '\0' '\n' < /proc/$MP/environ | grep -c '^ASTRAL_Q4_DEFAULT_SAMPLING=1$' || true)"
grep -E "^(MemFree|MemAvailable|Shmem):" /proc/meminfo
bash "$LAB/pkg/tools/driver_guard.sh" check "$LAB/evidence/driver-baseline.txt" > /dev/null 2>&1 && echo "guard unchanged" || echo "guard rc=3 after"
LOG=$P/logs/requests.jsonl; n0=$(wc -l < "$LOG")
echo "== rs_prodchk.sh (through nginx 127.0.0.1:28343; the key is never printed)"
bash "$LAB/scratch/rs/rs_prodchk.sh" || echo "rs_prodchk rc=$?"
echo "== sampling of the check requests (production request log since the checks began)"
tail -n +$((n0+1)) "$LOG" | python3 -IB -c '
import json, sys
filled = {}
for l in sys.stdin:
    x = json.loads(l); d = x.get("data") or {}
    if x["event"] == "request_prompt":
        filled[x["request_id"]] = d.get("sampling_filled")
    elif x["event"] == "request_end":
        print("  %s filled %s mode %s finish %s" % (x["request_id"].split("_")[0].split("-")[0], filled.get(x["request_id"]), d.get("mode"), d.get("finish")))
'
