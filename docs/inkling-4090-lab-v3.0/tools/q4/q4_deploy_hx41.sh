#!/usr/bin/env bash
# Deploy HX41 (v3.0.433) to ~/qwen4-prod: fork beb0e0f binary + ASTRAL_Q4_TOPK5=1 on top of the v3.0.431 run.sh (A class: the
# indexer's kept blocks from a sampled first pass, the same outputs; HX41 HT1-HT5 PASS. beb0e0f = b8d4f0b (HX41's binary) + the park
# admission / save_ring / park_bytes fixes, checked by q4_pk_regress.sh: ref = test 7/7, A4 unparked in 73 ms).
# Backups: bin/astral.bfbf9458, run.sh.pre-hx41-20261214, IDENTITY.json.pre-hx41-20261214. Rollback: cp bin/astral.bfbf9458 bin/astral;
# cp run.sh.pre-hx41-20261214 run.sh; cp IDENTITY.json.pre-hx41-20261214 IDENTITY.json; sudo -n /usr/bin/systemctl restart openclaw-qwen38-next.service
# usage (from $LAB): bash scratch/q4_deploy_hx41.sh > runs/q4/deploy_hx41.txt 2>&1
set -eu
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service
NEW="$LAB/runs/q4/bin/astral-q4-beb0e0fe"
NEW_SHA=156f6c4e3b72ad39b2c419f25248e122a808993269f9c5cd0e5d756c97cb9db0; OLD_SHA=669f8e7523f3c9d7ff6db4fc5b9491864562827ef37139ac93520f4233e1317f
cd "$P"
[ "$(sha256sum "$NEW" | cut -d' ' -f1)" = "$NEW_SHA" ] || { echo "new binary sha mismatch"; exit 1; }
guard > /dev/null 2>&1 || { echo "guard rc=3 before"; exit 3; }
[ "$(sha256sum bin/astral | cut -d' ' -f1)" = "$OLD_SHA" ] || { echo "prod binary is not bfbf945"; exit 1; }
for f in bin/astral.bfbf9458 run.sh.pre-hx41-20261214 IDENTITY.json.pre-hx41-20261214; do [ -e "$f" ] && { echo "$f exists"; exit 1; }; done
cp -p bin/astral bin/astral.bfbf9458; cp -p run.sh run.sh.pre-hx41-20261214; cp -p IDENTITY.json IDENTITY.json.pre-hx41-20261214
cp "$NEW" bin/astral.new && chmod 755 bin/astral.new && mv bin/astral.new bin/astral
python3 -IB - "$P" <<'PY'
import hashlib, json, os, sys
P = sys.argv[1]
s = open(P + "/run.sh").read()
anchor = 'export ASTRAL_Q4_PF_F16S=1\n'
assert s.count(anchor) == 1 and "ASTRAL_Q4_TOPK5" not in s and "ASTRAL_Q4_TOPK4" not in s
s = s.replace(anchor, anchor + "export ASTRAL_Q4_TOPK5=1\n")
c = "# 2026-12-14 (v3.0.431, HX39 EQ1/EQ2 + HS1-HS3 PASS):"
assert s.count(c) == 1
s = s.replace(c, "# 2026-12-14 (v3.0.433, HX41 HT1-HT5 PASS): fork beb0e0f + ASTRAL_Q4_TOPK5=1 (indexer top-k from a sampled first pass,\n"
              "# the same outputs; park admission checks the device's free memory). Rollback: cp bin/astral.bfbf9458 bin/astral; cp run.sh.pre-hx41-20261214 run.sh;\n"
              "# cp IDENTITY.json.pre-hx41-20261214 IDENTITY.json; restart.\n" + c, 1)
open(P + "/run.sh.tmp", "w").write(s); os.chmod(P + "/run.sh.tmp", 0o755); os.replace(P + "/run.sh.tmp", P + "/run.sh")
sha = lambda f: hashlib.sha256(open(f, "rb").read()).hexdigest()
old = json.load(open(P + "/IDENTITY.json"))
prev = {k: old[k] for k in ("fork", "binary_sha256", "run_sha256")}
prev["rollback"] = ("cp bin/astral.bfbf9458 bin/astral; cp run.sh.pre-hx41-20261214 run.sh; cp IDENTITY.json.pre-hx41-20261214 IDENTITY.json; "
                    "sudo -n /usr/bin/systemctl restart openclaw-qwen38-next.service")
prev["previous"] = old["previous"]
new = dict(old)
new.update(source="CodexGame lab v3.0.433 (HX41 HT1-HT5 PASS; v3.0.431 + ASTRAL_Q4_TOPK5=1, A class; park fixes)",
           fork="lkyprogramer/inkling-4090-engine q4-m0 beb0e0f", binary_sha256=sha(P + "/bin/astral"), run_sha256=sha(P + "/run.sh"),
           updated="2026-12-14 (v3.0.433, indexer topk5 + park admission fixes)",
           env_added="ASTRAL_Q4_TOPK5=1 (after ASTRAL_Q4_PF_F16S=1)", previous=prev)
open(P + "/IDENTITY.json.tmp", "w").write(json.dumps(new, indent=1)); os.replace(P + "/IDENTITY.json.tmp", P + "/IDENTITY.json")
print("run.sh", new["run_sha256"][:16], "binary", new["binary_sha256"][:16])
PY
sh -n run.sh
sudo -n /usr/bin/systemctl restart "$PROD"; echo "restart rc=$? $(date -u +%T)"
up=1; for _ in $(seq 1 180); do curl -sf 127.0.0.1:18343/health > /dev/null && { up=0; break; }; sleep 1; done
echo "health up=$up $(date -u +%T) $(systemctl is-active "$PROD")"
pid=$(pgrep -f "qwen4-prod/bin/astral serve-qwen4" | head -1); echo "pid $pid exe $(sha256sum /proc/$pid/exe | cut -c1-16) TOPK5=$(tr '\0' '\n' < /proc/$pid/environ | grep -c '^ASTRAL_Q4_TOPK5=1$')"
guard > /dev/null 2>&1 && echo "guard unchanged" || echo "guard rc=3 after"
