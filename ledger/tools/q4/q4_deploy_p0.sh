#!/usr/bin/env bash
# Deploy P0 (v3.0.455) to ~/qwen4-prod: fork 009a130 binary + ASTRAL_Q4_LOOKUP=8 on top of the v3.0.445 run.sh (prompt lookup: a
# round's drafts from the latest earlier occurrence of the last 8 tokens in place of DFlash2's; sampled rounds keep the target's
# distribution, greedy rounds are B class). The other switches of 4fdf4bf..009a130 stay off. Gate: the pi A/B of v3.0.455
# (q4_pa_run_v4.sh). Files only: production stays STOPPED (user, 2026-12-15: until told to restore); prod_check runs at the restore.
# Backups: bin/astral.4fdf4bf0, run.sh.pre-p0-20261216, IDENTITY.json.pre-p0-20261216. Rollback: cp bin/astral.4fdf4bf0 bin/astral;
# cp run.sh.pre-p0-20261216 run.sh; cp IDENTITY.json.pre-p0-20261216 IDENTITY.json
# usage (from $LAB): bash scratch/q4_deploy_p0.sh > runs/q4/deploy_p0.txt 2>&1
set -eu
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service
NEW="$LAB/runs/q4/bin/astral-q4-009a130a"
NEW_SHA=6b21db9433dee01577ae04b407cd380349cacd90a861636aad3f4f2ffb1ea096; OLD_SHA=fc6badfb65797734a6c0023701cf9137e47e901bcfd912b840d93e603df54fda
cd "$P"
[ "$(sha256sum "$NEW" | cut -d' ' -f1)" = "$NEW_SHA" ] || { echo "new binary sha mismatch"; exit 1; }
guard > /dev/null 2>&1 || { echo "guard rc=3 before"; exit 3; }
[ "$(systemctl is-active "$PROD")" = inactive ] || { echo "production is not stopped"; exit 1; }
[ "$(sha256sum bin/astral | cut -d' ' -f1)" = "$OLD_SHA" ] || { echo "prod binary is not 4fdf4bf"; exit 1; }
for f in bin/astral.4fdf4bf0 run.sh.pre-p0-20261216 IDENTITY.json.pre-p0-20261216; do [ -e "$f" ] && { echo "$f exists"; exit 1; }; done
cp -p bin/astral bin/astral.4fdf4bf0; cp -p run.sh run.sh.pre-p0-20261216; cp -p IDENTITY.json IDENTITY.json.pre-p0-20261216
cp "$NEW" bin/astral.new && chmod 755 bin/astral.new && mv bin/astral.new bin/astral
python3 -IB - "$P" <<'PY'
import hashlib, json, os, sys
P = sys.argv[1]
s = open(P + "/run.sh").read()
anchor = 'export ASTRAL_Q4_BF16_TC_MIN=2\n'
assert s.count(anchor) == 1 and "ASTRAL_Q4_LOOKUP" not in s
s = s.replace(anchor, anchor + "export ASTRAL_Q4_LOOKUP=8\n")
c = "# 2026-12-15 (v3.0.445, HX53 PASS):"
assert s.count(c) == 1
s = s.replace(c, "# 2026-12-16 (v3.0.455, P0 pi A/B): fork 009a130 + ASTRAL_Q4_LOOKUP=8 (prompt lookup in place of DFlash2's proposal when the\n"
              "# last 8 tokens recur). Rollback: cp bin/astral.4fdf4bf0 bin/astral; cp run.sh.pre-p0-20261216 run.sh;\n"
              "# cp IDENTITY.json.pre-p0-20261216 IDENTITY.json; restart.\n" + c, 1)
open(P + "/run.sh.tmp", "w").write(s); os.chmod(P + "/run.sh.tmp", 0o755); os.replace(P + "/run.sh.tmp", P + "/run.sh")
sha = lambda f: hashlib.sha256(open(f, "rb").read()).hexdigest()
old = json.load(open(P + "/IDENTITY.json"))
prev = {k: old[k] for k in ("fork", "binary_sha256", "run_sha256")}
prev["rollback"] = ("cp bin/astral.4fdf4bf0 bin/astral; cp run.sh.pre-p0-20261216 run.sh; cp IDENTITY.json.pre-p0-20261216 IDENTITY.json; "
                    "(restart if running)")
prev["previous"] = old["previous"]
new = dict(old)
new.update(source="CodexGame lab v3.0.455 (P0 pi A/B; v3.0.445 + prompt lookup ASTRAL_Q4_LOOKUP=8)",
           fork="lkyprogramer/inkling-4090-engine q4-m0 009a130", binary_sha256=sha(P + "/bin/astral"), run_sha256=sha(P + "/run.sh"),
           updated="2026-12-16 (v3.0.455, ASTRAL_Q4_LOOKUP=8)",
           env_added="ASTRAL_Q4_LOOKUP=8 (after ASTRAL_Q4_BF16_TC_MIN=2)", previous=prev)
open(P + "/IDENTITY.json.tmp", "w").write(json.dumps(new, indent=1)); os.replace(P + "/IDENTITY.json.tmp", P + "/IDENTITY.json")
print("run.sh", new["run_sha256"][:16], "binary", new["binary_sha256"][:16])
PY
sh -n run.sh
echo "production $(systemctl is-active "$PROD") (left stopped); binary $(sha256sum bin/astral | cut -c1-16); LOOKUP lines $(grep -c '^export ASTRAL_Q4_LOOKUP=8$' run.sh)"
guard > /dev/null 2>&1 && echo "guard unchanged" || echo "guard rc=3 after"
