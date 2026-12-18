#!/usr/bin/env bash
# Deploy HX49 (v3.0.441) to ~/qwen4-prod: fork d1963e9 binary + ASTRAL_Q4_IQ_DQ3X=1 on top of the v3.0.439 run.sh (A class: the
# IQ3_XXS expert GEMVs of decode / verify with fewer integer instructions, the same bits; HX49 PASS).
# Backups: bin/astral.87031fba, run.sh.pre-hx49-20261215, IDENTITY.json.pre-hx49-20261215. Rollback: cp bin/astral.87031fba bin/astral;
# cp run.sh.pre-hx49-20261215 run.sh; cp IDENTITY.json.pre-hx49-20261215 IDENTITY.json; sudo -n /usr/bin/systemctl restart openclaw-qwen38-next.service
# usage (from $LAB): bash scratch/q4_deploy_hx49.sh > runs/q4/deploy_hx49.txt 2>&1
set -eu
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service
NEW="$LAB/runs/q4/bin/astral-q4-d1963e9f"
NEW_SHA=d2e122cf3d04a104843e6c1fd02985d7de5dc4b837e562d9ba5f847b47228bbb; OLD_SHA=d6f221a29a543eab4f2640a4aea661f288759c3d15daca6aab93a49754e27587
cd "$P"
[ "$(sha256sum "$NEW" | cut -d' ' -f1)" = "$NEW_SHA" ] || { echo "new binary sha mismatch"; exit 1; }
guard > /dev/null 2>&1 || { echo "guard rc=3 before"; exit 3; }
[ "$(sha256sum bin/astral | cut -d' ' -f1)" = "$OLD_SHA" ] || { echo "prod binary is not 87031fb"; exit 1; }
for f in bin/astral.87031fba run.sh.pre-hx49-20261215 IDENTITY.json.pre-hx49-20261215; do [ -e "$f" ] && { echo "$f exists"; exit 1; }; done
cp -p bin/astral bin/astral.87031fba; cp -p run.sh run.sh.pre-hx49-20261215; cp -p IDENTITY.json IDENTITY.json.pre-hx49-20261215
cp "$NEW" bin/astral.new && chmod 755 bin/astral.new && mv bin/astral.new bin/astral
python3 -IB - "$P" <<'PY'
import hashlib, json, os, sys
P = sys.argv[1]
s = open(P + "/run.sh").read()
anchor = 'export ASTRAL_Q4_REC_DIRECT=1\n'
assert s.count(anchor) == 1 and "ASTRAL_Q4_IQ_DQ3X" not in s
s = s.replace(anchor, anchor + "export ASTRAL_Q4_IQ_DQ3X=1\n")
c = "# 2026-12-15 (v3.0.439, HX48 PASS):"
assert s.count(c) == 1
s = s.replace(c, "# 2026-12-15 (v3.0.441, HX49 PASS): fork d1963e9 + ASTRAL_Q4_IQ_DQ3X=1 (IQ3_XXS expert GEMVs with fewer integer instructions,\n"
              "# the same bits). Rollback: cp bin/astral.87031fba bin/astral; cp run.sh.pre-hx49-20261215 run.sh;\n"
              "# cp IDENTITY.json.pre-hx49-20261215 IDENTITY.json; restart.\n" + c, 1)
open(P + "/run.sh.tmp", "w").write(s); os.chmod(P + "/run.sh.tmp", 0o755); os.replace(P + "/run.sh.tmp", P + "/run.sh")
sha = lambda f: hashlib.sha256(open(f, "rb").read()).hexdigest()
old = json.load(open(P + "/IDENTITY.json"))
prev = {k: old[k] for k in ("fork", "binary_sha256", "run_sha256")}
prev["rollback"] = ("cp bin/astral.87031fba bin/astral; cp run.sh.pre-hx49-20261215 run.sh; cp IDENTITY.json.pre-hx49-20261215 IDENTITY.json; "
                    "sudo -n /usr/bin/systemctl restart openclaw-qwen38-next.service")
prev["previous"] = old["previous"]
new = dict(old)
new.update(source="CodexGame lab v3.0.441 (HX49 PASS; v3.0.439 + IQ3_XXS expert GEMVs with fewer integer instructions, A class)",
           fork="lkyprogramer/inkling-4090-engine q4-m0 d1963e9", binary_sha256=sha(P + "/bin/astral"), run_sha256=sha(P + "/run.sh"),
           updated="2026-12-15 (v3.0.441, ASTRAL_Q4_IQ_DQ3X)",
           env_added="ASTRAL_Q4_IQ_DQ3X=1 (after ASTRAL_Q4_REC_DIRECT=1)", previous=prev)
open(P + "/IDENTITY.json.tmp", "w").write(json.dumps(new, indent=1)); os.replace(P + "/IDENTITY.json.tmp", P + "/IDENTITY.json")
print("run.sh", new["run_sha256"][:16], "binary", new["binary_sha256"][:16])
PY
sh -n run.sh
sudo -n /usr/bin/systemctl restart "$PROD"; echo "restart rc=$? $(date -u +%T)"
up=1; for _ in $(seq 1 180); do curl -sf 127.0.0.1:18343/health > /dev/null && { up=0; break; }; sleep 1; done
echo "health up=$up $(date -u +%T) $(systemctl is-active "$PROD")"
pid=$(pgrep -f "qwen4-prod/bin/astral serve-qwen4" | head -1); echo "pid $pid exe $(sha256sum /proc/$pid/exe | cut -c1-16) DQ3X=$(tr '\0' '\n' < /proc/$pid/environ | grep -c '^ASTRAL_Q4_IQ_DQ3X=1$')"
guard > /dev/null 2>&1 && echo "guard unchanged" || echo "guard rc=3 after"
