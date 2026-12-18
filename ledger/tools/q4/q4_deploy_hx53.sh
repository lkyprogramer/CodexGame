#!/usr/bin/env bash
# Deploy HX53 (v3.0.445) to ~/qwen4-prod: fork 4fdf4bf binary + ASTRAL_Q4_BF16_TC_MIN=2 on top of the v3.0.444 run.sh (B class:
# the HC dz projections of verifies of 3 to 8 tokens on tensor cores; HX53 PASS). Files only: production stays STOPPED (user,
# 2026-12-15: until told to restore); prod_check runs at the restore.
# Backups: bin/astral.70f425a4, run.sh.pre-hx53-20261215, IDENTITY.json.pre-hx53-20261215. Rollback: cp bin/astral.70f425a4 bin/astral;
# cp run.sh.pre-hx53-20261215 run.sh; cp IDENTITY.json.pre-hx53-20261215 IDENTITY.json
# usage (from $LAB): bash scratch/q4_deploy_hx53.sh > runs/q4/deploy_hx53.txt 2>&1
set -eu
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service
NEW="$LAB/runs/q4/bin/astral-q4-4fdf4bf0"
NEW_SHA=fc6badfb65797734a6c0023701cf9137e47e901bcfd912b840d93e603df54fda; OLD_SHA=5ff1dca7bfe70ada82ef11a55b01f07881782c8330867e4c46265ac0ee538144
cd "$P"
[ "$(sha256sum "$NEW" | cut -d' ' -f1)" = "$NEW_SHA" ] || { echo "new binary sha mismatch"; exit 1; }
guard > /dev/null 2>&1 || { echo "guard rc=3 before"; exit 3; }
[ "$(systemctl is-active "$PROD")" = inactive ] || { echo "production is not stopped"; exit 1; }
[ "$(sha256sum bin/astral | cut -d' ' -f1)" = "$OLD_SHA" ] || { echo "prod binary is not 70f425a"; exit 1; }
for f in bin/astral.70f425a4 run.sh.pre-hx53-20261215 IDENTITY.json.pre-hx53-20261215; do [ -e "$f" ] && { echo "$f exists"; exit 1; }; done
cp -p bin/astral bin/astral.70f425a4; cp -p run.sh run.sh.pre-hx53-20261215; cp -p IDENTITY.json IDENTITY.json.pre-hx53-20261215
cp "$NEW" bin/astral.new && chmod 755 bin/astral.new && mv bin/astral.new bin/astral
python3 -IB - "$P" <<'PY'
import hashlib, json, os, sys
P = sys.argv[1]
s = open(P + "/run.sh").read()
anchor = 'export ASTRAL_Q4_HC_MIX_TC=2\n'
assert s.count(anchor) == 1 and "ASTRAL_Q4_BF16_TC_MIN" not in s
s = s.replace(anchor, anchor + "export ASTRAL_Q4_BF16_TC_MIN=2\n")
c = "# 2026-12-15 (v3.0.444, HX52 PASS):"
assert s.count(c) == 1
s = s.replace(c, "# 2026-12-15 (v3.0.445, HX53 PASS): fork 4fdf4bf + ASTRAL_Q4_BF16_TC_MIN=2 (B class: the HC dz projections of\n"
              "# verifies of 3 to 8 tokens on tensor cores). Rollback: cp bin/astral.70f425a4 bin/astral; cp run.sh.pre-hx53-20261215 run.sh;\n"
              "# cp IDENTITY.json.pre-hx53-20261215 IDENTITY.json; restart.\n" + c, 1)
open(P + "/run.sh.tmp", "w").write(s); os.chmod(P + "/run.sh.tmp", 0o755); os.replace(P + "/run.sh.tmp", P + "/run.sh")
sha = lambda f: hashlib.sha256(open(f, "rb").read()).hexdigest()
old = json.load(open(P + "/IDENTITY.json"))
prev = {k: old[k] for k in ("fork", "binary_sha256", "run_sha256")}
prev["rollback"] = ("cp bin/astral.70f425a4 bin/astral; cp run.sh.pre-hx53-20261215 run.sh; cp IDENTITY.json.pre-hx53-20261215 IDENTITY.json; "
                    "(restart if running)")
prev["previous"] = old["previous"]
new = dict(old)
new.update(source="CodexGame lab v3.0.445 (HX53 PASS; v3.0.444 + HC dz projections of 3- to 8-token verifies on tensor cores, B class)",
           fork="lkyprogramer/inkling-4090-engine q4-m0 4fdf4bf", binary_sha256=sha(P + "/bin/astral"), run_sha256=sha(P + "/run.sh"),
           updated="2026-12-15 (v3.0.445, ASTRAL_Q4_BF16_TC_MIN=2)",
           env_added="ASTRAL_Q4_BF16_TC_MIN=2 (after ASTRAL_Q4_HC_MIX_TC=2)", previous=prev)
open(P + "/IDENTITY.json.tmp", "w").write(json.dumps(new, indent=1)); os.replace(P + "/IDENTITY.json.tmp", P + "/IDENTITY.json")
print("run.sh", new["run_sha256"][:16], "binary", new["binary_sha256"][:16])
PY
sh -n run.sh
echo "production $(systemctl is-active "$PROD") (left stopped); binary $(sha256sum bin/astral | cut -c1-16); BF16_TC_MIN lines $(grep -c '^export ASTRAL_Q4_BF16_TC_MIN=2$' run.sh)"
guard > /dev/null 2>&1 && echo "guard unchanged" || echo "guard rc=3 after"
