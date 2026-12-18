#!/usr/bin/env bash
# Deploy HX36 (v3.0.428) to /home/hhtele/qwen4-prod: fork cd56e43 binary + ASTRAL_Q4_HEAD=hybrid on top of the v3.0.426 run.sh (B class:
# the LM head's draft-vocabulary rows stay Q8_0, the others run in NVFP4 on tensor cores; HX36 EQ1/EQ2 + HS1-HS3 PASS).
# Backups: bin/astral.aa15285f, run.sh.pre-hx36-20261214, IDENTITY.json.pre-hx36-20261214. Rollback: cp bin/astral.aa15285f bin/astral;
# cp run.sh.pre-hx36-20261214 run.sh; cp IDENTITY.json.pre-hx36-20261214 IDENTITY.json; sudo -n /usr/bin/systemctl restart openclaw-qwen38-next.service
# usage (from $LAB): bash scratch/q4_deploy_hx36.sh > runs/q4/deploy_hx36.txt 2>&1
set -eu
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
P=/home/hhtele/qwen4-prod; PROD=openclaw-qwen38-next.service
NEW="$LAB/runs/q4/bin/astral-q4-cd56e43a"
NEW_SHA=61aadf6252378637045038a4a48d58ee39cddfc06f174a8dda8caddf63516a9a; OLD_SHA=6b4bec386ea0f3e0cd919eb5c4147ce8e7af672a8b138975a1a0b22230ca2f19
cd "$P"
[ "$(sha256sum "$NEW" | cut -d' ' -f1)" = "$NEW_SHA" ] || { echo "new binary sha mismatch"; exit 1; }
guard > /dev/null 2>&1 || { echo "guard rc=3 before"; exit 3; }
[ "$(sha256sum bin/astral | cut -d' ' -f1)" = "$OLD_SHA" ] || { echo "prod binary is not aa15285"; exit 1; }
for f in bin/astral.aa15285f run.sh.pre-hx36-20261214 IDENTITY.json.pre-hx36-20261214; do [ -e "$f" ] && { echo "$f exists"; exit 1; }; done
cp -p bin/astral bin/astral.aa15285f; cp -p run.sh run.sh.pre-hx36-20261214; cp -p IDENTITY.json IDENTITY.json.pre-hx36-20261214
cp "$NEW" bin/astral.new && chmod 755 bin/astral.new && mv bin/astral.new bin/astral
python3 -IB - "$P" <<'PY'
import hashlib, json, os, sys
P = sys.argv[1]
s = open(P + "/run.sh").read()
anchor = 'export ASTRAL_Q4_AHEAD_VMAX=3\n'
assert s.count(anchor) == 1 and "ASTRAL_Q4_HEAD" not in s
s = s.replace(anchor, anchor + "export ASTRAL_Q4_HEAD=hybrid\n")
c = "# 2026-12-14 (v3.0.426, HX34 PASS):"
assert s.count(c) == 1
s = s.replace(c, "# 2026-12-14 (v3.0.428, HX36 EQ1/EQ2 + HS1-HS3 PASS): fork cd56e43 + ASTRAL_Q4_HEAD=hybrid (the LM head's draft-vocabulary rows\n"
              "# in Q8_0 as before, the others NVFP4 on tensor cores; B class). Rollback: cp bin/astral.aa15285f bin/astral; cp run.sh.pre-hx36-20261214 run.sh;\n"
              "# cp IDENTITY.json.pre-hx36-20261214 IDENTITY.json; restart.\n" + c, 1)
open(P + "/run.sh.tmp", "w").write(s); os.chmod(P + "/run.sh.tmp", 0o755); os.replace(P + "/run.sh.tmp", P + "/run.sh")
sha = lambda f: hashlib.sha256(open(f, "rb").read()).hexdigest()
old = json.load(open(P + "/IDENTITY.json"))
prev = {k: old[k] for k in ("fork", "binary_sha256", "run_sha256")}
prev["rollback"] = ("cp bin/astral.aa15285f bin/astral; cp run.sh.pre-hx36-20261214 run.sh; cp IDENTITY.json.pre-hx36-20261214 IDENTITY.json; "
                    "sudo -n /usr/bin/systemctl restart openclaw-qwen38-next.service")
prev["previous"] = old["previous"]
new = dict(old)
new.update(source="CodexGame lab v3.0.428 (HX36 EQ1/EQ2 + HS1-HS3 PASS; v3.0.426 + ASTRAL_Q4_HEAD=hybrid, B class)",
           fork="lkyprogramer/inkling-4090-engine q4-m0 cd56e43", binary_sha256=sha(P + "/bin/astral"), run_sha256=sha(P + "/run.sh"),
           updated="2026-12-14 (v3.0.428, hybrid LM head: Q8_0 draft-vocabulary rows + NVFP4 rest on tensor cores)",
           env_added="ASTRAL_Q4_HEAD=hybrid (after ASTRAL_Q4_AHEAD_VMAX=3)", previous=prev)
open(P + "/IDENTITY.json.tmp", "w").write(json.dumps(new, indent=1)); os.replace(P + "/IDENTITY.json.tmp", P + "/IDENTITY.json")
print("run.sh", new["run_sha256"][:16], "binary", new["binary_sha256"][:16])
PY
sh -n run.sh
sudo -n /usr/bin/systemctl restart "$PROD"; echo "restart rc=$? $(date -u +%T)"
up=1; for _ in $(seq 1 180); do curl -sf 127.0.0.1:18343/health > /dev/null && { up=0; break; }; sleep 1; done
echo "health up=$up $(date -u +%T) $(systemctl is-active "$PROD")"
pid=$(pgrep -f "qwen4-prod/bin/astral serve-qwen4" | head -1); echo "pid $pid exe $(sha256sum /proc/$pid/exe | cut -c1-16) HEAD=$(tr '\0' '\n' < /proc/$pid/environ | grep -c '^ASTRAL_Q4_HEAD=hybrid$')"
guard > /dev/null 2>&1 && echo "guard unchanged" || echo "guard rc=3 after"
