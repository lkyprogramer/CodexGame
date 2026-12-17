#!/usr/bin/env bash
# Deploy Q4-26 (v3.0.463) to ~/qwen4-prod: the fork binary astral-q4-af9f7a0e (76e66c6 + the shared prefix pool, the same tree
# as the pushed q4-m0 commit) and, on run.sh's PARK line, ASTRAL_Q4_PREFIX_POOL=12 (a prompt's leading system turns are stored on
# the host tier, at most 12, and a new conversation of the same client starts from them). Gates: q4_pool_gate.sh and the HTTP gate
# q4_sched_http.sh with the pool, v3.0.463. Stops production, swaps, starts it, waits for ready and checks the server's environment.
# Backups: bin/astral.a05798d4, run.sh.pre-pool-20261217, IDENTITY.json.pre-pool-20261217.
# Rollback: sudo -n /usr/bin/systemctl stop openclaw-qwen38-next.service; cp bin/astral.a05798d4 bin/astral;
#   cp run.sh.pre-pool-20261217 run.sh; cp IDENTITY.json.pre-pool-20261217 IDENTITY.json; sudo -n /usr/bin/systemctl start openclaw-qwen38-next.service
# (the pool off alone, binary kept: remove ASTRAL_Q4_PREFIX_POOL=12 from the PARK line and restart.)
# usage (from $LAB): bash scratch/pool/q4_deploy_pool.sh <pushed fork commit> > runs/q4/deploy_pool.txt 2>&1
set -eu
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
FORK=${1:?pushed fork commit}
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service
NEW="$LAB/runs/q4/bin/astral-q4-af9f7a0e"
NEW_SHA=a8d44c09f90e2fbf73bc3106de6a0caaff18904c9844de036dde4c2c41282fb1; OLD_SHA=96cfa3a35652ea45030e951484d0b67bddc0f738005ea1fa065030e2444513fd
cd "$P"
[ "$(sha256sum "$NEW" | cut -d' ' -f1)" = "$NEW_SHA" ] || { echo "new binary sha mismatch"; exit 1; }
bash "$LAB/pkg/tools/driver_guard.sh" check "$LAB/evidence/driver-baseline.txt" > /dev/null 2>&1 || { echo "guard rc=3 before"; exit 3; }
[ "$(sha256sum bin/astral | cut -d' ' -f1)" = "$OLD_SHA" ] || { echo "prod binary is not 76e66c6"; exit 1; }
for f in bin/astral.a05798d4 run.sh.pre-pool-20261217 IDENTITY.json.pre-pool-20261217; do [ -e "$f" ] && { echo "$f exists"; exit 1; }; done
[ "$(grep -c '^export ASTRAL_Q4_PARK=3400 ASTRAL_Q4_HOST_PARK=30720 ASTRAL_Q4_DROP_LOAD_CACHE=1 ASTRAL_SCHED=1 ASTRAL_CLAMP_MAX_TOKENS=1$' run.sh)" = 1 ] || { echo "run.sh PARK line not as expected"; exit 1; }
sudo -n /usr/bin/systemctl stop "$PROD"; echo "$(date +%T) production stopped ($(systemctl is-active "$PROD" || true))"
cp -p bin/astral bin/astral.a05798d4; cp -p run.sh run.sh.pre-pool-20261217; cp -p IDENTITY.json IDENTITY.json.pre-pool-20261217
cp "$NEW" bin/astral.new && chmod 755 bin/astral.new && mv bin/astral.new bin/astral
python3 -IB - "$P" "$FORK" <<'PY'
import hashlib, json, os, sys
P, fork = sys.argv[1], sys.argv[2]
s = open(P + "/run.sh").read()
anchor = "export ASTRAL_Q4_PARK=3400 ASTRAL_Q4_HOST_PARK=30720 ASTRAL_Q4_DROP_LOAD_CACHE=1 ASTRAL_SCHED=1 ASTRAL_CLAMP_MAX_TOKENS=1\n"
assert s.count(anchor) == 1 and "ASTRAL_Q4_PREFIX_POOL" not in s
s = s.replace(anchor, "export ASTRAL_Q4_PARK=3400 ASTRAL_Q4_HOST_PARK=30720 ASTRAL_Q4_DROP_LOAD_CACHE=1 ASTRAL_SCHED=1 ASTRAL_Q4_PREFIX_POOL=12 ASTRAL_CLAMP_MAX_TOKENS=1\n")
c = "# 2026-12-17 (v3.0.462, Q4-25 scheduling):"
assert s.count(c) == 1
s = s.replace(c, "# 2026-12-17 (v3.0.463, Q4-26 shared prefix pool): fork %s + ASTRAL_Q4_PREFIX_POOL=12 (a prompt's leading system turns\n"
              "# are stored on the host tier; a new conversation of the same client starts from them).\n"
              "# Rollback: cp bin/astral.a05798d4 bin/astral; cp run.sh.pre-pool-20261217 run.sh; cp IDENTITY.json.pre-pool-20261217 IDENTITY.json; restart.\n" % fork[:7] + c, 1)
open(P + "/run.sh.tmp", "w").write(s); os.chmod(P + "/run.sh.tmp", 0o755); os.replace(P + "/run.sh.tmp", P + "/run.sh")
sha = lambda f: hashlib.sha256(open(f, "rb").read()).hexdigest()
old = json.load(open(P + "/IDENTITY.json"))
prev = {k: old[k] for k in ("fork", "binary_sha256", "run_sha256")}
prev["rollback"] = "cp bin/astral.a05798d4 bin/astral; cp run.sh.pre-pool-20261217 run.sh; cp IDENTITY.json.pre-pool-20261217 IDENTITY.json; (restart if running)"
prev["previous"] = old["previous"]
new = dict(old)
new.update(source="CodexGame lab v3.0.463 (Q4-26 shared prefix pool; v3.0.462 + ASTRAL_Q4_PREFIX_POOL=12)",
           fork="lkyprogramer/inkling-4090-engine q4-m0 %s (binary built from af9f7a0e, the same tree)" % fork[:7],
           binary_sha256=sha(P + "/bin/astral"), run_sha256=sha(P + "/run.sh"), updated="2026-12-17 (v3.0.463, shared prefix pool)",
           env_added="ASTRAL_Q4_PREFIX_POOL=12 (on the ASTRAL_Q4_PARK line)", previous=prev)
open(P + "/IDENTITY.json.tmp", "w").write(json.dumps(new, indent=1)); os.replace(P + "/IDENTITY.json.tmp", P + "/IDENTITY.json")
print("run.sh", new["run_sha256"][:16], "binary", new["binary_sha256"][:16])
PY
sh -n run.sh
sudo -n /usr/bin/systemctl start "$PROD"
ok=0; for i in $(seq 1 72); do sleep 5; curl -sf -m 3 http://127.0.0.1:18343/ready > /dev/null 2>&1 && { ok=1; echo "$(date +%T) production ready after $((i*5)) s"; break; }; done
[ $ok = 1 ] || echo "production not ready after 360 s"
echo "production $(systemctl is-active "$PROD")"
MP=$(systemctl show -p MainPID --value "$PROD")
echo "main pid runs bin/astral: $(tr '\0' ' ' < /proc/$MP/cmdline | grep -c "$P/bin/astral" || true); ASTRAL_Q4_PREFIX_POOL=12 in its environment: $(tr '\0' '\n' < /proc/$MP/environ | grep -c '^ASTRAL_Q4_PREFIX_POOL=12$' || true)"
grep -E "^(MemFree|MemAvailable|Shmem):" /proc/meminfo
bash "$LAB/pkg/tools/driver_guard.sh" check "$LAB/evidence/driver-baseline.txt" > /dev/null 2>&1 && echo "guard unchanged" || echo "guard rc=3 after"
