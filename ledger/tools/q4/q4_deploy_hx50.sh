#!/usr/bin/env bash
# Deploy HX50 (v3.0.442) to ~/qwen4-prod: fork 200be5a binary + ASTRAL_Q4_DENSE_TC_MIN=2 on top of the v3.0.439 run.sh (B class:
# verifies of 3 to 8 tokens run the six-bit dense matrices on tensor cores; HX50 PASS). Files only: production stays STOPPED (user,
# 2026-12-15: until told to restore); prod_check runs at the restore.
# Backups: bin/astral.87031fba, run.sh.pre-hx50-20261215, IDENTITY.json.pre-hx50-20261215. Rollback: cp bin/astral.87031fba bin/astral;
# cp run.sh.pre-hx50-20261215 run.sh; cp IDENTITY.json.pre-hx50-20261215 IDENTITY.json
# usage (from $LAB): bash scratch/q4_deploy_hx50.sh > runs/q4/deploy_hx50.txt 2>&1
set -eu
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service
NEW="$LAB/runs/q4/bin/astral-q4-200be5a0"
NEW_SHA=beab47241466cd2238b3e2f8bd3980bbd509e0c5167754d3cc9cf7a2017c3462; OLD_SHA=d6f221a29a543eab4f2640a4aea661f288759c3d15daca6aab93a49754e27587
cd "$P"
[ "$(sha256sum "$NEW" | cut -d' ' -f1)" = "$NEW_SHA" ] || { echo "new binary sha mismatch"; exit 1; }
guard > /dev/null 2>&1 || { echo "guard rc=3 before"; exit 3; }
[ "$(systemctl is-active "$PROD")" = inactive ] || { echo "production is not stopped"; exit 1; }
[ "$(sha256sum bin/astral | cut -d' ' -f1)" = "$OLD_SHA" ] || { echo "prod binary is not 87031fb"; exit 1; }
for f in bin/astral.87031fba run.sh.pre-hx50-20261215 IDENTITY.json.pre-hx50-20261215; do [ -e "$f" ] && { echo "$f exists"; exit 1; }; done
cp -p bin/astral bin/astral.87031fba; cp -p run.sh run.sh.pre-hx50-20261215; cp -p IDENTITY.json IDENTITY.json.pre-hx50-20261215
cp "$NEW" bin/astral.new && chmod 755 bin/astral.new && mv bin/astral.new bin/astral
python3 -IB - "$P" <<'PY'
import hashlib, json, os, sys
P = sys.argv[1]
s = open(P + "/run.sh").read()
anchor = 'export ASTRAL_Q4_REC_DIRECT=1\n'
assert s.count(anchor) == 1 and "ASTRAL_Q4_DENSE_TC_MIN" not in s
s = s.replace(anchor, anchor + "export ASTRAL_Q4_DENSE_TC_MIN=2\n")
c = "# 2026-12-15 (v3.0.439, HX48 PASS):"
assert s.count(c) == 1
s = s.replace(c, "# 2026-12-15 (v3.0.442, HX50 PASS): fork 200be5a + ASTRAL_Q4_DENSE_TC_MIN=2 (B class: verifies of 3 to 8 tokens run\n"
              "# the six-bit dense matrices on tensor cores). Rollback: cp bin/astral.87031fba bin/astral; cp run.sh.pre-hx50-20261215 run.sh;\n"
              "# cp IDENTITY.json.pre-hx50-20261215 IDENTITY.json; restart.\n" + c, 1)
open(P + "/run.sh.tmp", "w").write(s); os.chmod(P + "/run.sh.tmp", 0o755); os.replace(P + "/run.sh.tmp", P + "/run.sh")
sha = lambda f: hashlib.sha256(open(f, "rb").read()).hexdigest()
old = json.load(open(P + "/IDENTITY.json"))
prev = {k: old[k] for k in ("fork", "binary_sha256", "run_sha256")}
prev["rollback"] = ("cp bin/astral.87031fba bin/astral; cp run.sh.pre-hx50-20261215 run.sh; cp IDENTITY.json.pre-hx50-20261215 IDENTITY.json; "
                    "(restart if running)")
prev["previous"] = old["previous"]
new = dict(old)
new.update(source="CodexGame lab v3.0.442 (HX50 PASS; v3.0.439 + six-bit dense matrices of 3- to 8-token verifies on tensor cores, B class)",
           fork="lkyprogramer/inkling-4090-engine q4-m0 200be5a", binary_sha256=sha(P + "/bin/astral"), run_sha256=sha(P + "/run.sh"),
           updated="2026-12-15 (v3.0.442, ASTRAL_Q4_DENSE_TC_MIN=2)",
           env_added="ASTRAL_Q4_DENSE_TC_MIN=2 (after ASTRAL_Q4_REC_DIRECT=1)", previous=prev)
open(P + "/IDENTITY.json.tmp", "w").write(json.dumps(new, indent=1)); os.replace(P + "/IDENTITY.json.tmp", P + "/IDENTITY.json")
print("run.sh", new["run_sha256"][:16], "binary", new["binary_sha256"][:16])
PY
sh -n run.sh
echo "production $(systemctl is-active "$PROD") (left stopped); binary $(sha256sum bin/astral | cut -c1-16); TC_MIN lines $(grep -c '^export ASTRAL_Q4_DENSE_TC_MIN=2$' run.sh)"
guard > /dev/null 2>&1 && echo "guard unchanged" || echo "guard rc=3 after"
