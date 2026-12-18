#!/usr/bin/env bash
# Deploy Q4-24 (v3.0.461) to ~/qwen4-prod: the fork binary astral-q4-364a29a7 (0e7e070 + the host tier for parked conversations,
# the same tree as the pushed q4-m0 commit) and, on run.sh's PARK line, ASTRAL_Q4_HOST_PARK=30720 (page-locked chunks of 256 MiB
# taken from free memory as conversations are demoted, at most 30 GiB) and ASTRAL_Q4_DROP_LOAD_CACHE=1 (the page cache of the files
# read only at load goes back to free memory; the embedding and PLE tables' ranges stay). Gates: G1 / G3 / HP-P (q4_hp_gate.sh) and
# the HTTP gate (q4_hp_http.sh), v3.0.461. Stops production, swaps, starts it, waits for ready and reads the startup lines.
# Backups: bin/astral.0e7e0707, run.sh.pre-hp-20261217, IDENTITY.json.pre-hp-20261217.
# Rollback: sudo -n /usr/bin/systemctl stop openclaw-qwen38-next.service; cp bin/astral.0e7e0707 bin/astral;
#   cp run.sh.pre-hp-20261217 run.sh; cp IDENTITY.json.pre-hp-20261217 IDENTITY.json; sudo -n /usr/bin/systemctl start openclaw-qwen38-next.service
# usage (from $LAB): bash scratch/hp/q4_deploy_hp.sh <pushed fork commit> > runs/q4/deploy_hp.txt 2>&1
set -eu
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
FORK=${1:?pushed fork commit}
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service; OUT="$HOME/strata-0.2.3/run-iq3xxs.out"
NEW="$LAB/runs/q4/bin/astral-q4-364a29a7"
NEW_SHA=48e038f217ef68fec0202eeb451d183b01c4d756cbec3c69373397dc2f18a836; OLD_SHA=665c8abbe315faf1b374c8a703234f1c08da4e9afb7fee0d4b4d6a1a59e54d8c
cd "$P"
[ "$(sha256sum "$NEW" | cut -d' ' -f1)" = "$NEW_SHA" ] || { echo "new binary sha mismatch"; exit 1; }
bash "$LAB/pkg/tools/driver_guard.sh" check "$LAB/evidence/driver-baseline.txt" > /dev/null 2>&1 || { echo "guard rc=3 before"; exit 3; }
[ "$(sha256sum bin/astral | cut -d' ' -f1)" = "$OLD_SHA" ] || { echo "prod binary is not 0e7e070"; exit 1; }
for f in bin/astral.0e7e0707 run.sh.pre-hp-20261217 IDENTITY.json.pre-hp-20261217; do [ -e "$f" ] && { echo "$f exists"; exit 1; }; done
[ "$(grep -c '^export ASTRAL_Q4_PARK=3400 ASTRAL_CLAMP_MAX_TOKENS=1$' run.sh)" = 1 ] || { echo "run.sh PARK line not as expected"; exit 1; }
sudo -n /usr/bin/systemctl stop "$PROD"; echo "$(date +%T) production stopped ($(systemctl is-active "$PROD" || true))"
cp -p bin/astral bin/astral.0e7e0707; cp -p run.sh run.sh.pre-hp-20261217; cp -p IDENTITY.json IDENTITY.json.pre-hp-20261217
cp "$NEW" bin/astral.new && chmod 755 bin/astral.new && mv bin/astral.new bin/astral
python3 -IB - "$P" "$FORK" <<'PY'
import hashlib, json, os, sys
P, fork = sys.argv[1], sys.argv[2]
s = open(P + "/run.sh").read()
anchor = "export ASTRAL_Q4_PARK=3400 ASTRAL_CLAMP_MAX_TOKENS=1\n"
assert s.count(anchor) == 1 and "ASTRAL_Q4_HOST_PARK" not in s
s = s.replace(anchor, "export ASTRAL_Q4_PARK=3400 ASTRAL_Q4_HOST_PARK=30720 ASTRAL_Q4_DROP_LOAD_CACHE=1 ASTRAL_CLAMP_MAX_TOKENS=1\n")
c = "# 2026-12-16 (v3.0.456, Responses for Codex):"
assert s.count(c) == 1
s = s.replace(c, "# 2026-12-17 (v3.0.461, Q4-24 host tier): fork %s + ASTRAL_Q4_HOST_PARK=30720 ASTRAL_Q4_DROP_LOAD_CACHE=1 (parked\n"
              "# conversations demoted to page-locked host memory taken from free memory, at most 30 GiB; load-only page cache dropped).\n"
              "# Rollback: cp bin/astral.0e7e0707 bin/astral; cp run.sh.pre-hp-20261217 run.sh; cp IDENTITY.json.pre-hp-20261217 IDENTITY.json; restart.\n" % fork[:7] + c, 1)
open(P + "/run.sh.tmp", "w").write(s); os.chmod(P + "/run.sh.tmp", 0o755); os.replace(P + "/run.sh.tmp", P + "/run.sh")
sha = lambda f: hashlib.sha256(open(f, "rb").read()).hexdigest()
old = json.load(open(P + "/IDENTITY.json"))
prev = {k: old[k] for k in ("fork", "binary_sha256", "run_sha256")}
prev["rollback"] = "cp bin/astral.0e7e0707 bin/astral; cp run.sh.pre-hp-20261217 run.sh; cp IDENTITY.json.pre-hp-20261217 IDENTITY.json; (restart if running)"
prev["previous"] = old["previous"]
new = dict(old)
new.update(source="CodexGame lab v3.0.461 (Q4-24 host tier for parked conversations; v3.0.457 + ASTRAL_Q4_HOST_PARK and ASTRAL_Q4_DROP_LOAD_CACHE)",
           fork="lkyprogramer/inkling-4090-engine q4-m0 %s (binary built from 364a29a7, the same tree)" % fork[:7],
           binary_sha256=sha(P + "/bin/astral"), run_sha256=sha(P + "/run.sh"), updated="2026-12-17 (v3.0.461, host tier)",
           env_added="ASTRAL_Q4_HOST_PARK=30720 ASTRAL_Q4_DROP_LOAD_CACHE=1 (on the ASTRAL_Q4_PARK line)", previous=prev)
open(P + "/IDENTITY.json.tmp", "w").write(json.dumps(new, indent=1)); os.replace(P + "/IDENTITY.json.tmp", P + "/IDENTITY.json")
print("run.sh", new["run_sha256"][:16], "binary", new["binary_sha256"][:16])
PY
sh -n run.sh
n0=$(wc -l < "$OUT")
sudo -n /usr/bin/systemctl start "$PROD"
ok=0; for i in $(seq 1 72); do sleep 5; curl -sf -m 3 http://127.0.0.1:18343/ready > /dev/null 2>&1 && { ok=1; echo "$(date +%T) production ready after $((i*5)) s"; break; }; done
[ $ok = 1 ] || echo "production not ready after 360 s"
echo "production $(systemctl is-active "$PROD")"
tail -n +$((n0+1)) "$OUT" | grep -E "host tier|page cache|tables read" | sed "s#$HOME/#~/#" || true
grep -E "^(MemFree|MemAvailable|Shmem):" /proc/meminfo
bash "$LAB/pkg/tools/driver_guard.sh" check "$LAB/evidence/driver-baseline.txt" > /dev/null 2>&1 && echo "guard unchanged" || echo "guard rc=3 after"
