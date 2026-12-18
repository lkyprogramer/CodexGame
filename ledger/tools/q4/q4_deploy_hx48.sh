#!/usr/bin/env bash
# Deploy HX48 (v3.0.439) to ~/qwen4-prod: fork 87031fb binary + ASTRAL_Q4_REC_DIRECT=1 on top of the v3.0.438 run.sh (A class: a
# state-only verify writes its record directly instead of scratch plus device copies, the same bytes; HX48 PASS).
# Backups: bin/astral.f8b1d34e, run.sh.pre-hx48-20261215, IDENTITY.json.pre-hx48-20261215. Rollback: cp bin/astral.f8b1d34e bin/astral;
# cp run.sh.pre-hx48-20261215 run.sh; cp IDENTITY.json.pre-hx48-20261215 IDENTITY.json; sudo -n /usr/bin/systemctl restart openclaw-qwen38-next.service
# usage (from $LAB): bash scratch/q4_deploy_hx48.sh > runs/q4/deploy_hx48.txt 2>&1
set -eu
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service
NEW="$LAB/runs/q4/bin/astral-q4-87031fba"
NEW_SHA=d6f221a29a543eab4f2640a4aea661f288759c3d15daca6aab93a49754e27587; OLD_SHA=f3661f450fe9fcf630ec27952279f09540021b6632cb0829ae721d8aafbf2ab9
cd "$P"
[ "$(sha256sum "$NEW" | cut -d' ' -f1)" = "$NEW_SHA" ] || { echo "new binary sha mismatch"; exit 1; }
guard > /dev/null 2>&1 || { echo "guard rc=3 before"; exit 3; }
[ "$(sha256sum bin/astral | cut -d' ' -f1)" = "$OLD_SHA" ] || { echo "prod binary is not f8b1d34"; exit 1; }
for f in bin/astral.f8b1d34e run.sh.pre-hx48-20261215 IDENTITY.json.pre-hx48-20261215; do [ -e "$f" ] && { echo "$f exists"; exit 1; }; done
cp -p bin/astral bin/astral.f8b1d34e; cp -p run.sh run.sh.pre-hx48-20261215; cp -p IDENTITY.json IDENTITY.json.pre-hx48-20261215
cp "$NEW" bin/astral.new && chmod 755 bin/astral.new && mv bin/astral.new bin/astral
python3 -IB - "$P" <<'PY'
import hashlib, json, os, sys
P = sys.argv[1]
s = open(P + "/run.sh").read()
anchor = 'export ASTRAL_Q4_SNAP_BATCH=1\n'
assert s.count(anchor) == 1 and "ASTRAL_Q4_REC_DIRECT" not in s
s = s.replace(anchor, anchor + "export ASTRAL_Q4_REC_DIRECT=1\n")
c = "# 2026-12-15 (v3.0.438, HX47 PASS):"
assert s.count(c) == 1
s = s.replace(c, "# 2026-12-15 (v3.0.439, HX48 PASS): fork 87031fb + ASTRAL_Q4_REC_DIRECT=1 (a state-only verify writes its record directly,\n"
              "# the same bytes). Rollback: cp bin/astral.f8b1d34e bin/astral; cp run.sh.pre-hx48-20261215 run.sh;\n"
              "# cp IDENTITY.json.pre-hx48-20261215 IDENTITY.json; restart.\n" + c, 1)
open(P + "/run.sh.tmp", "w").write(s); os.chmod(P + "/run.sh.tmp", 0o755); os.replace(P + "/run.sh.tmp", P + "/run.sh")
sha = lambda f: hashlib.sha256(open(f, "rb").read()).hexdigest()
old = json.load(open(P + "/IDENTITY.json"))
prev = {k: old[k] for k in ("fork", "binary_sha256", "run_sha256")}
prev["rollback"] = ("cp bin/astral.f8b1d34e bin/astral; cp run.sh.pre-hx48-20261215 run.sh; cp IDENTITY.json.pre-hx48-20261215 IDENTITY.json; "
                    "sudo -n /usr/bin/systemctl restart openclaw-qwen38-next.service")
prev["previous"] = old["previous"]
new = dict(old)
new.update(source="CodexGame lab v3.0.439 (HX48 PASS; v3.0.438 + record direct write in state-only verifies, A class)",
           fork="lkyprogramer/inkling-4090-engine q4-m0 87031fb", binary_sha256=sha(P + "/bin/astral"), run_sha256=sha(P + "/run.sh"),
           updated="2026-12-15 (v3.0.439, ASTRAL_Q4_REC_DIRECT)",
           env_added="ASTRAL_Q4_REC_DIRECT=1 (after ASTRAL_Q4_SNAP_BATCH=1)", previous=prev)
open(P + "/IDENTITY.json.tmp", "w").write(json.dumps(new, indent=1)); os.replace(P + "/IDENTITY.json.tmp", P + "/IDENTITY.json")
print("run.sh", new["run_sha256"][:16], "binary", new["binary_sha256"][:16])
PY
sh -n run.sh
sudo -n /usr/bin/systemctl restart "$PROD"; echo "restart rc=$? $(date -u +%T)"
up=1; for _ in $(seq 1 180); do curl -sf 127.0.0.1:18343/health > /dev/null && { up=0; break; }; sleep 1; done
echo "health up=$up $(date -u +%T) $(systemctl is-active "$PROD")"
pid=$(pgrep -f "qwen4-prod/bin/astral serve-qwen4" | head -1); echo "pid $pid exe $(sha256sum /proc/$pid/exe | cut -c1-16) REC=$(tr '\0' '\n' < /proc/$pid/environ | grep -c '^ASTRAL_Q4_REC_DIRECT=1$')"
guard > /dev/null 2>&1 && echo "guard unchanged" || echo "guard rc=3 after"
