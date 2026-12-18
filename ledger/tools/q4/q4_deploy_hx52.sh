#!/usr/bin/env bash
# Deploy HX52 (v3.0.444) to ~/qwen4-prod: fork 70f425a binary + ASTRAL_Q4_HC_MIX_TC=2 on top of the v3.0.443 run.sh (B class:
# the HC mix of verifies of 3 to 8 tokens on tensor cores; HX52 PASS). Files only: production stays STOPPED (user,
# 2026-12-15: until told to restore); prod_check runs at the restore.
# Backups: bin/astral.35411458, run.sh.pre-hx52-20261215, IDENTITY.json.pre-hx52-20261215. Rollback: cp bin/astral.35411458 bin/astral;
# cp run.sh.pre-hx52-20261215 run.sh; cp IDENTITY.json.pre-hx52-20261215 IDENTITY.json
# usage (from $LAB): bash scratch/q4_deploy_hx52.sh > runs/q4/deploy_hx52.txt 2>&1
set -eu
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service
NEW="$LAB/runs/q4/bin/astral-q4-70f425a4"
NEW_SHA=5ff1dca7bfe70ada82ef11a55b01f07881782c8330867e4c46265ac0ee538144; OLD_SHA=c127438441338ade6ad2af9e0750bad141ace2500dd503abd8da8a69af64f529
cd "$P"
[ "$(sha256sum "$NEW" | cut -d' ' -f1)" = "$NEW_SHA" ] || { echo "new binary sha mismatch"; exit 1; }
guard > /dev/null 2>&1 || { echo "guard rc=3 before"; exit 3; }
[ "$(systemctl is-active "$PROD")" = inactive ] || { echo "production is not stopped"; exit 1; }
[ "$(sha256sum bin/astral | cut -d' ' -f1)" = "$OLD_SHA" ] || { echo "prod binary is not 3541145"; exit 1; }
for f in bin/astral.35411458 run.sh.pre-hx52-20261215 IDENTITY.json.pre-hx52-20261215; do [ -e "$f" ] && { echo "$f exists"; exit 1; }; done
cp -p bin/astral bin/astral.35411458; cp -p run.sh run.sh.pre-hx52-20261215; cp -p IDENTITY.json IDENTITY.json.pre-hx52-20261215
cp "$NEW" bin/astral.new && chmod 755 bin/astral.new && mv bin/astral.new bin/astral
python3 -IB - "$P" <<'PY'
import hashlib, json, os, sys
P = sys.argv[1]
s = open(P + "/run.sh").read()
anchor = 'export ASTRAL_Q4_DENSE_TC_MIN=2\n'
assert s.count(anchor) == 1 and "ASTRAL_Q4_HC_MIX_TC" not in s
s = s.replace(anchor, anchor + "export ASTRAL_Q4_HC_MIX_TC=2\n")
c = "# 2026-12-15 (v3.0.443, HX51 PASS):"
assert s.count(c) == 1
s = s.replace(c, "# 2026-12-15 (v3.0.444, HX52 PASS): fork 70f425a + ASTRAL_Q4_HC_MIX_TC=2 (B class: the HC mix of verifies of 3 to 8\n"
              "# tokens on tensor cores). Rollback: cp bin/astral.35411458 bin/astral; cp run.sh.pre-hx52-20261215 run.sh;\n"
              "# cp IDENTITY.json.pre-hx52-20261215 IDENTITY.json; restart.\n" + c, 1)
open(P + "/run.sh.tmp", "w").write(s); os.chmod(P + "/run.sh.tmp", 0o755); os.replace(P + "/run.sh.tmp", P + "/run.sh")
sha = lambda f: hashlib.sha256(open(f, "rb").read()).hexdigest()
old = json.load(open(P + "/IDENTITY.json"))
prev = {k: old[k] for k in ("fork", "binary_sha256", "run_sha256")}
prev["rollback"] = ("cp bin/astral.35411458 bin/astral; cp run.sh.pre-hx52-20261215 run.sh; cp IDENTITY.json.pre-hx52-20261215 IDENTITY.json; "
                    "(restart if running)")
prev["previous"] = old["previous"]
new = dict(old)
new.update(source="CodexGame lab v3.0.444 (HX52 PASS; v3.0.443 + HC mix of 3- to 8-token verifies on tensor cores, B class)",
           fork="lkyprogramer/inkling-4090-engine q4-m0 70f425a", binary_sha256=sha(P + "/bin/astral"), run_sha256=sha(P + "/run.sh"),
           updated="2026-12-15 (v3.0.444, ASTRAL_Q4_HC_MIX_TC=2)",
           env_added="ASTRAL_Q4_HC_MIX_TC=2 (after ASTRAL_Q4_DENSE_TC_MIN=2)", previous=prev)
open(P + "/IDENTITY.json.tmp", "w").write(json.dumps(new, indent=1)); os.replace(P + "/IDENTITY.json.tmp", P + "/IDENTITY.json")
print("run.sh", new["run_sha256"][:16], "binary", new["binary_sha256"][:16])
PY
sh -n run.sh
echo "production $(systemctl is-active "$PROD") (left stopped); binary $(sha256sum bin/astral | cut -c1-16); HC_MIX_TC lines $(grep -c '^export ASTRAL_Q4_HC_MIX_TC=2$' run.sh)"
guard > /dev/null 2>&1 && echo "guard unchanged" || echo "guard rc=3 after"
