#!/usr/bin/env bash
# Deploy HX34 (v3.0.426) to /home/hhtele/qwen4-prod: fork aa15285 binary + ASTRAL_Q4_ROUTER_FUSE=2, ASTRAL_Q4_AHEAD_V=16 (after the
# earlier AHEAD_V=0, so it wins) and ASTRAL_Q4_AHEAD_VMAX=3 on top of the v3.0.425 run.sh (A class: the same output bits; HX34 HT1-HT4 PASS).
# Backups: bin/astral.ae8b9426, run.sh.pre-hx34-20261214, IDENTITY.json.pre-hx34-20261214. Rollback: cp bin/astral.ae8b9426 bin/astral;
# cp run.sh.pre-hx34-20261214 run.sh; cp IDENTITY.json.pre-hx34-20261214 IDENTITY.json; sudo -n /usr/bin/systemctl restart openclaw-qwen38-next.service
# usage (from $LAB): bash scratch/q4_deploy_hx34.sh > runs/q4/deploy_hx34.txt 2>&1
set -eu
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
P=/home/hhtele/qwen4-prod; PROD=openclaw-qwen38-next.service
NEW="$LAB/runs/q4/bin/astral-q4-aa15285f"
NEW_SHA=6b4bec386ea0f3e0cd919eb5c4147ce8e7af672a8b138975a1a0b22230ca2f19; OLD_SHA=fc84c773d6f56a4690cd7387860baacddf156b691d2d7f3f099838618775b45a
cd "$P"
[ "$(sha256sum "$NEW" | cut -d' ' -f1)" = "$NEW_SHA" ] || { echo "new binary sha mismatch"; exit 1; }
guard > /dev/null 2>&1 || { echo "guard rc=3 before"; exit 3; }
[ "$(sha256sum bin/astral | cut -d' ' -f1)" = "$OLD_SHA" ] || { echo "prod binary is not ae8b942"; exit 1; }
for f in bin/astral.ae8b9426 run.sh.pre-hx34-20261214 IDENTITY.json.pre-hx34-20261214; do [ -e "$f" ] && { echo "$f exists"; exit 1; }; done
cp -p bin/astral bin/astral.ae8b9426; cp -p run.sh run.sh.pre-hx34-20261214; cp -p IDENTITY.json IDENTITY.json.pre-hx34-20261214
cp "$NEW" bin/astral.new && chmod 755 bin/astral.new && mv bin/astral.new bin/astral
python3 -IB - "$P" <<'PY'
import hashlib, json, os, sys
P = sys.argv[1]
s = open(P + "/run.sh").read()
anchor = 'export ASTRAL_Q4_IQ_DQ=1\n'
assert s.count(anchor) == 1 and "ASTRAL_Q4_ROUTER_FUSE" not in s and "ASTRAL_Q4_AHEAD_VMAX" not in s and s.count("ASTRAL_Q4_AHEAD_V=0") == 1
s = s.replace(anchor, anchor + "export ASTRAL_Q4_ROUTER_FUSE=2\nexport ASTRAL_Q4_AHEAD_V=16\nexport ASTRAL_Q4_AHEAD_VMAX=3\n")
c = "# 2026-12-13 (v3.0.425, HX31 EQ1/EQ2 PASS + HX33 PASS):"
assert s.count(c) == 1
s = s.replace(c, "# 2026-12-14 (v3.0.426, HX34 PASS): fork aa15285 + ASTRAL_Q4_ROUTER_FUSE=2 (router GEMV, top k and quantize in one launch) and\n"
              "# ASTRAL_Q4_AHEAD_V=16 (overrides the AHEAD_V=0 above) with ASTRAL_Q4_AHEAD_VMAX=3 (L2 read-ahead for verify launches of at most\n"
              "# 3 tokens); same output bits. Rollback: cp bin/astral.ae8b9426 bin/astral; cp run.sh.pre-hx34-20261214 run.sh;\n"
              "# cp IDENTITY.json.pre-hx34-20261214 IDENTITY.json; restart.\n" + c, 1)
open(P + "/run.sh.tmp", "w").write(s); os.chmod(P + "/run.sh.tmp", 0o755); os.replace(P + "/run.sh.tmp", P + "/run.sh")
sha = lambda f: hashlib.sha256(open(f, "rb").read()).hexdigest()
old = json.load(open(P + "/IDENTITY.json"))
prev = {k: old[k] for k in ("fork", "binary_sha256", "run_sha256")}
prev["rollback"] = ("cp bin/astral.ae8b9426 bin/astral; cp run.sh.pre-hx34-20261214 run.sh; cp IDENTITY.json.pre-hx34-20261214 IDENTITY.json; "
                    "sudo -n /usr/bin/systemctl restart openclaw-qwen38-next.service")
prev["previous"] = old["previous"]
new = dict(old)
new.update(source="CodexGame lab v3.0.426 (HX34 HT1-HT4 PASS; v3.0.425 + ROUTER_FUSE=2, AHEAD_V=16, AHEAD_VMAX=3, A class)",
           fork="lkyprogramer/inkling-4090-engine q4-m0 aa15285", binary_sha256=sha(P + "/bin/astral"), run_sha256=sha(P + "/run.sh"),
           updated="2026-12-14 (v3.0.426, ROUTER_FUSE=2 + verify read-ahead to 3 tokens)",
           env_added="ASTRAL_Q4_ROUTER_FUSE=2, ASTRAL_Q4_AHEAD_V=16, ASTRAL_Q4_AHEAD_VMAX=3 (after ASTRAL_Q4_IQ_DQ=1)", previous=prev)
open(P + "/IDENTITY.json.tmp", "w").write(json.dumps(new, indent=1)); os.replace(P + "/IDENTITY.json.tmp", P + "/IDENTITY.json")
print("run.sh", new["run_sha256"][:16], "binary", new["binary_sha256"][:16])
PY
sh -n run.sh
sudo -n /usr/bin/systemctl restart "$PROD"; echo "restart rc=$? $(date -u +%T)"
up=1; for _ in $(seq 1 180); do curl -sf 127.0.0.1:18343/health > /dev/null && { up=0; break; }; sleep 1; done
echo "health up=$up $(date -u +%T) $(systemctl is-active "$PROD")"
pid=$(pgrep -f "qwen4-prod/bin/astral serve-qwen4" | head -1); echo "pid $pid exe $(sha256sum /proc/$pid/exe | cut -c1-16) RF=$(tr '\0' '\n' < /proc/$pid/environ | grep -c '^ASTRAL_Q4_ROUTER_FUSE=2$') AV=$(tr '\0' '\n' < /proc/$pid/environ | grep -E '^ASTRAL_Q4_AHEAD_V(MAX)?=' | tr '\n' ' ')"
guard > /dev/null 2>&1 && echo "guard unchanged" || echo "guard rc=3 after"
