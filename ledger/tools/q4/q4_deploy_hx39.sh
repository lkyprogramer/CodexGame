#!/usr/bin/env bash
# Deploy HX39 (v3.0.431) to ~/qwen4-prod: fork bfbf945 binary + ASTRAL_Q4_PF_F16S=1 on top of the v3.0.428 run.sh (B class:
# prefill launches keep the four residual streams in f16; HX39 EQ1/EQ2 + HS1-HS3 PASS).
# Backups: bin/astral.cd56e43a, run.sh.pre-hx39-20261214, IDENTITY.json.pre-hx39-20261214. Rollback: cp bin/astral.cd56e43a bin/astral;
# cp run.sh.pre-hx39-20261214 run.sh; cp IDENTITY.json.pre-hx39-20261214 IDENTITY.json; sudo -n /usr/bin/systemctl restart openclaw-qwen38-next.service
# usage (from $LAB): bash scratch/q4_deploy_hx39.sh > runs/q4/deploy_hx39.txt 2>&1
set -eu
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service
NEW="$LAB/runs/q4/bin/astral-q4-bfbf9458"
NEW_SHA=669f8e7523f3c9d7ff6db4fc5b9491864562827ef37139ac93520f4233e1317f; OLD_SHA=61aadf6252378637045038a4a48d58ee39cddfc06f174a8dda8caddf63516a9a
cd "$P"
[ "$(sha256sum "$NEW" | cut -d' ' -f1)" = "$NEW_SHA" ] || { echo "new binary sha mismatch"; exit 1; }
guard > /dev/null 2>&1 || { echo "guard rc=3 before"; exit 3; }
[ "$(sha256sum bin/astral | cut -d' ' -f1)" = "$OLD_SHA" ] || { echo "prod binary is not cd56e43"; exit 1; }
for f in bin/astral.cd56e43a run.sh.pre-hx39-20261214 IDENTITY.json.pre-hx39-20261214; do [ -e "$f" ] && { echo "$f exists"; exit 1; }; done
cp -p bin/astral bin/astral.cd56e43a; cp -p run.sh run.sh.pre-hx39-20261214; cp -p IDENTITY.json IDENTITY.json.pre-hx39-20261214
cp "$NEW" bin/astral.new && chmod 755 bin/astral.new && mv bin/astral.new bin/astral
python3 -IB - "$P" <<'PY'
import hashlib, json, os, sys
P = sys.argv[1]
s = open(P + "/run.sh").read()
anchor = 'export ASTRAL_Q4_HEAD=hybrid\n'
assert s.count(anchor) == 1 and "ASTRAL_Q4_PF_BF16S" not in s and "ASTRAL_Q4_PF_F16S" not in s
s = s.replace(anchor, anchor + "export ASTRAL_Q4_PF_F16S=1\n")
c = "# 2026-12-14 (v3.0.428, HX36 EQ1/EQ2 + HS1-HS3 PASS):"
assert s.count(c) == 1
s = s.replace(c, "# 2026-12-14 (v3.0.431, HX39 EQ1/EQ2 + HS1-HS3 PASS): fork bfbf945 + ASTRAL_Q4_PF_F16S=1 (prefill keeps the residual streams\n"
              "# in f16; decode / verify unchanged; B class). Rollback: cp bin/astral.cd56e43a bin/astral; cp run.sh.pre-hx39-20261214 run.sh;\n"
              "# cp IDENTITY.json.pre-hx39-20261214 IDENTITY.json; restart.\n" + c, 1)
open(P + "/run.sh.tmp", "w").write(s); os.chmod(P + "/run.sh.tmp", 0o755); os.replace(P + "/run.sh.tmp", P + "/run.sh")
sha = lambda f: hashlib.sha256(open(f, "rb").read()).hexdigest()
old = json.load(open(P + "/IDENTITY.json"))
prev = {k: old[k] for k in ("fork", "binary_sha256", "run_sha256")}
prev["rollback"] = ("cp bin/astral.cd56e43a bin/astral; cp run.sh.pre-hx39-20261214 run.sh; cp IDENTITY.json.pre-hx39-20261214 IDENTITY.json; "
                    "sudo -n /usr/bin/systemctl restart openclaw-qwen38-next.service")
prev["previous"] = old["previous"]
new = dict(old)
new.update(source="CodexGame lab v3.0.431 (HX39 EQ1/EQ2 + HS1-HS3 PASS; v3.0.428 + ASTRAL_Q4_PF_F16S=1, B class)",
           fork="lkyprogramer/inkling-4090-engine q4-m0 bfbf945", binary_sha256=sha(P + "/bin/astral"), run_sha256=sha(P + "/run.sh"),
           updated="2026-12-14 (v3.0.431, f16 residual streams in prefill)",
           env_added="ASTRAL_Q4_PF_F16S=1 (after ASTRAL_Q4_HEAD=hybrid)", previous=prev)
open(P + "/IDENTITY.json.tmp", "w").write(json.dumps(new, indent=1)); os.replace(P + "/IDENTITY.json.tmp", P + "/IDENTITY.json")
print("run.sh", new["run_sha256"][:16], "binary", new["binary_sha256"][:16])
PY
sh -n run.sh
sudo -n /usr/bin/systemctl restart "$PROD"; echo "restart rc=$? $(date -u +%T)"
up=1; for _ in $(seq 1 180); do curl -sf 127.0.0.1:18343/health > /dev/null && { up=0; break; }; sleep 1; done
echo "health up=$up $(date -u +%T) $(systemctl is-active "$PROD")"
pid=$(pgrep -f "qwen4-prod/bin/astral serve-qwen4" | head -1); echo "pid $pid exe $(sha256sum /proc/$pid/exe | cut -c1-16) F16S=$(tr '\0' '\n' < /proc/$pid/environ | grep -c '^ASTRAL_Q4_PF_F16S=1$')"
guard > /dev/null 2>&1 && echo "guard unchanged" || echo "guard rc=3 after"
