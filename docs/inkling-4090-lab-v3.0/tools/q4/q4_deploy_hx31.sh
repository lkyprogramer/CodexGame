#!/usr/bin/env bash
# Deploy HX31 (v3.0.425) to /home/hhtele/qwen4-prod: fork ae8b942 binary + ASTRAL_Q4_IQ_DQ=1 on top of the v3.0.424 run.sh (B class:
# the IQ3_XXS / IQ3_S routed experts at up to 8 tokens with int8 activations; quality: HX31 EQ1-EQ2 PASS; speed: HX33 HS1-HS3 PASS,
# after HX31 HOLD on single-request speed rules and HX32 HOLD on a 32-token floor).
# Backups: bin/astral.74b45fe7, run.sh.pre-hx31-20261213, IDENTITY.json.pre-hx31-20261213. Rollback: cp bin/astral.74b45fe7 bin/astral;
# cp run.sh.pre-hx31-20261213 run.sh; cp IDENTITY.json.pre-hx31-20261213 IDENTITY.json; sudo -n /usr/bin/systemctl restart openclaw-qwen38-next.service
# usage (from $LAB): bash scratch/q4_deploy_hx31.sh > runs/q4/deploy_hx31.txt 2>&1
set -eu
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
P=/home/hhtele/qwen4-prod; PROD=openclaw-qwen38-next.service
NEW="$LAB/runs/q4/bin/astral-q4-ae8b9426"
NEW_SHA=fc84c773d6f56a4690cd7387860baacddf156b691d2d7f3f099838618775b45a; OLD_SHA=9a27b612a6637a1ba351cbcb22fcf3bcaf16e96279d6947bbff707bd5290d4f0
cd "$P"
[ "$(sha256sum "$NEW" | cut -d' ' -f1)" = "$NEW_SHA" ] || { echo "new binary sha mismatch"; exit 1; }
guard > /dev/null 2>&1 || { echo "guard rc=3 before"; exit 3; }
[ "$(sha256sum bin/astral | cut -d' ' -f1)" = "$OLD_SHA" ] || { echo "prod binary is not 74b45fe"; exit 1; }
for f in bin/astral.74b45fe7 run.sh.pre-hx31-20261213 IDENTITY.json.pre-hx31-20261213; do [ -e "$f" ] && { echo "$f exists"; exit 1; }; done
cp -p bin/astral bin/astral.74b45fe7; cp -p run.sh run.sh.pre-hx31-20261213; cp -p IDENTITY.json IDENTITY.json.pre-hx31-20261213
cp "$NEW" bin/astral.new && chmod 755 bin/astral.new && mv bin/astral.new bin/astral
python3 -IB - "$P" <<'PY'
import hashlib, json, os, sys
P = sys.argv[1]
s = open(P + "/run.sh").read()
anchor = 'export ASTRAL_Q4_PAR=1\n'
assert s.count(anchor) == 1 and "ASTRAL_Q4_IQ_DQ" not in s
s = s.replace(anchor, anchor + "export ASTRAL_Q4_IQ_DQ=1\n")
c = "# 2026-12-13 (v3.0.424, HX30 PASS):"
assert s.count(c) == 1
s = s.replace(c, "# 2026-12-13 (v3.0.425, HX31 EQ1/EQ2 PASS + HX33 PASS): fork ae8b942 + ASTRAL_Q4_IQ_DQ=1 (B class: IQ3 routed experts with int8\n"
              "# activations at up to 8 tokens). Rollback: cp bin/astral.74b45fe7 bin/astral; cp run.sh.pre-hx31-20261213 run.sh;\n"
              "# cp IDENTITY.json.pre-hx31-20261213 IDENTITY.json; restart.\n" + c, 1)
open(P + "/run.sh.tmp", "w").write(s); os.chmod(P + "/run.sh.tmp", 0o755); os.replace(P + "/run.sh.tmp", P + "/run.sh")
sha = lambda f: hashlib.sha256(open(f, "rb").read()).hexdigest()
old = json.load(open(P + "/IDENTITY.json"))
prev = {k: old[k] for k in ("fork", "binary_sha256", "run_sha256")}
prev["rollback"] = ("cp bin/astral.74b45fe7 bin/astral; cp run.sh.pre-hx31-20261213 run.sh; cp IDENTITY.json.pre-hx31-20261213 IDENTITY.json; "
                    "sudo -n /usr/bin/systemctl restart openclaw-qwen38-next.service")
prev["previous"] = old["previous"]
new = dict(old)
new.update(source="CodexGame lab v3.0.425 (HX31 EQ1-EQ2 PASS, HX33 HS1-HS3 PASS; v3.0.424 + ASTRAL_Q4_IQ_DQ, B class)",
           fork="lkyprogramer/inkling-4090-engine q4-m0 ae8b942", binary_sha256=sha(P + "/bin/astral"), run_sha256=sha(P + "/run.sh"),
           updated="2026-12-13 (v3.0.425, ASTRAL_Q4_IQ_DQ)", env_added="ASTRAL_Q4_IQ_DQ=1 (after ASTRAL_Q4_PAR=1)", previous=prev)
open(P + "/IDENTITY.json.tmp", "w").write(json.dumps(new, indent=1)); os.replace(P + "/IDENTITY.json.tmp", P + "/IDENTITY.json")
print("run.sh", new["run_sha256"][:16], "binary", new["binary_sha256"][:16])
PY
sh -n run.sh
sudo -n /usr/bin/systemctl restart "$PROD"; echo "restart rc=$? $(date -u +%T)"
up=1; for _ in $(seq 1 180); do curl -sf 127.0.0.1:18343/health > /dev/null && { up=0; break; }; sleep 1; done
echo "health up=$up $(date -u +%T) $(systemctl is-active "$PROD")"
pid=$(pgrep -f "qwen4-prod/bin/astral serve-qwen4" | head -1); echo "pid $pid exe $(sha256sum /proc/$pid/exe | cut -c1-16) DQ=$(tr '\0' '\n' < /proc/$pid/environ | grep -c '^ASTRAL_Q4_IQ_DQ=1$')"
guard > /dev/null 2>&1 && echo "guard unchanged" || echo "guard rc=3 after"
