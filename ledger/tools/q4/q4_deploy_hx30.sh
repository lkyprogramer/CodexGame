#!/usr/bin/env bash
# Deploy HX30 (v3.0.424) to /home/hhtele/qwen4-prod: fork 74b45fe binary + ASTRAL_Q4_PAR=1 on top of the v3.0.423 run.sh.
# Backups: bin/astral.c5e0b319, run.sh.pre-hx30-20261213, IDENTITY.json.pre-hx30-20261213. Rollback: cp bin/astral.c5e0b319 bin/astral;
# cp run.sh.pre-hx30-20261213 run.sh; cp IDENTITY.json.pre-hx30-20261213 IDENTITY.json; sudo -n /usr/bin/systemctl restart openclaw-qwen38-next.service
# usage (from $LAB): bash scratch/q4_deploy_hx30.sh > runs/q4/deploy_hx30.txt 2>&1
set -eu
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
P=/home/hhtele/qwen4-prod; PROD=openclaw-qwen38-next.service
NEW="$LAB/runs/q4/bin/astral-q4-74b45fe7"
NEW_SHA=9a27b612a6637a1ba351cbcb22fcf3bcaf16e96279d6947bbff707bd5290d4f0; OLD_SHA=871f3d4e3720edb8d93257ae9ab7a54eafdd52b2d8eb33a7ef370c55f03cc32a
cd "$P"
[ "$(sha256sum "$NEW" | cut -d' ' -f1)" = "$NEW_SHA" ] || { echo "new binary sha mismatch"; exit 1; }
guard > /dev/null 2>&1 || { echo "guard rc=3 before"; exit 3; }
if [ -e bin/astral.c5e0b319 ]; then
  # resume after the first attempt (v3.0.424) stopped at the run.sh check: its backups and binary copy must be intact
  [ "$(sha256sum bin/astral.c5e0b319 | cut -d' ' -f1)" = "$OLD_SHA" ] || { echo "backup binary is not c5e0b31"; exit 1; }
  [ "$(sha256sum bin/astral | cut -d' ' -f1)" = "$NEW_SHA" ] || { echo "resume: bin/astral is not 74b45fe"; exit 1; }
  cmp -s run.sh run.sh.pre-hx30-20261213 && cmp -s IDENTITY.json IDENTITY.json.pre-hx30-20261213 || { echo "resume: run.sh or IDENTITY changed"; exit 1; }
  echo "resume: backups intact"
else
  [ "$(sha256sum bin/astral | cut -d' ' -f1)" = "$OLD_SHA" ] || { echo "prod binary is not c5e0b31"; exit 1; }
  for f in run.sh.pre-hx30-20261213 IDENTITY.json.pre-hx30-20261213; do [ -e "$f" ] && { echo "$f exists"; exit 1; }; done
  cp -p bin/astral bin/astral.c5e0b319; cp -p run.sh run.sh.pre-hx30-20261213; cp -p IDENTITY.json IDENTITY.json.pre-hx30-20261213
  cp "$NEW" bin/astral.new && chmod 755 bin/astral.new && mv bin/astral.new bin/astral
fi
python3 -IB - "$P" <<'PY'
import hashlib, json, os, sys
P = sys.argv[1]
s = open(P + "/run.sh").read()
anchor = 'export ASTRAL_Q4_IQ_MRX=1 ASTRAL_Q4_TOPK_SEG=1 ASTRAL_Q4_DRAFT_ATTN2=1 ASTRAL_Q4_DRAFT_VOCAB="$P/draft_vocab_freq64k.txt"\n'
assert s.count(anchor) == 1 and "ASTRAL_Q4_PAR=" not in s
s = s.replace(anchor, anchor + "export ASTRAL_Q4_PAR=1\n")
c = "# 2026-12-13 (v3.0.423, HX29 PASS):"
assert s.count(c) == 1
s = s.replace(c, "# 2026-12-13 (v3.0.424, HX30 PASS): fork 74b45fe + ASTRAL_Q4_PAR=1 (independent layer work on a second lane, same bits): decode\n"
              "# about 3% faster. Rollback: cp bin/astral.c5e0b319 bin/astral; cp run.sh.pre-hx30-20261213 run.sh; cp IDENTITY.json.pre-hx30-20261213\n"
              "# IDENTITY.json; restart.\n" + c, 1)
open(P + "/run.sh.tmp", "w").write(s); os.chmod(P + "/run.sh.tmp", 0o755); os.replace(P + "/run.sh.tmp", P + "/run.sh")
sha = lambda f: hashlib.sha256(open(f, "rb").read()).hexdigest()
old = json.load(open(P + "/IDENTITY.json"))
prev = {k: old[k] for k in ("fork", "binary_sha256", "run_sha256")}
prev["rollback"] = ("cp bin/astral.c5e0b319 bin/astral; cp run.sh.pre-hx30-20261213 run.sh; cp IDENTITY.json.pre-hx30-20261213 IDENTITY.json; "
                    "sudo -n /usr/bin/systemctl restart openclaw-qwen38-next.service")
prev["previous"] = old["previous"]
new = dict(old)
new.update(source="CodexGame lab v3.0.424 (HX30 PASS: HT1-HT4; v3.0.423 + ASTRAL_Q4_PAR)",
           fork="lkyprogramer/inkling-4090-engine q4-m0 74b45fe", binary_sha256=sha(P + "/bin/astral"), run_sha256=sha(P + "/run.sh"),
           updated="2026-12-13 (v3.0.424, ASTRAL_Q4_PAR)", env_added="ASTRAL_Q4_PAR=1 (after the v3.0.423 line)", previous=prev)
open(P + "/IDENTITY.json.tmp", "w").write(json.dumps(new, indent=1)); os.replace(P + "/IDENTITY.json.tmp", P + "/IDENTITY.json")
print("run.sh", new["run_sha256"][:16], "binary", new["binary_sha256"][:16])
PY
sh -n run.sh
sudo -n /usr/bin/systemctl restart "$PROD"; echo "restart rc=$? $(date -u +%T)"
up=1; for _ in $(seq 1 180); do curl -sf 127.0.0.1:18343/health > /dev/null && { up=0; break; }; sleep 1; done
echo "health up=$up $(date -u +%T) $(systemctl is-active "$PROD")"
pid=$(pgrep -f "qwen4-prod/bin/astral serve-qwen4" | head -1); echo "pid $pid exe $(sha256sum /proc/$pid/exe | cut -c1-16) PAR=$(tr '\0' '\n' < /proc/$pid/environ | grep -c '^ASTRAL_Q4_PAR=1$')"
guard > /dev/null 2>&1 && echo "guard unchanged" || echo "guard rc=3 after"
