#!/usr/bin/env bash
# Deploy HX29 (v3.0.423) to /home/hhtele/qwen4-prod: fork c5e0b31 binary + ASTRAL_Q4_IQ_MRX=1 ASTRAL_Q4_TOPK_SEG=1 ASTRAL_Q4_DRAFT_ATTN2=1
# ASTRAL_Q4_DRAFT_VOCAB=$P/draft_vocab_freq64k.txt on top of the v3.0.418 run.sh. Backups: bin/astral.4dfa4c4c, run.sh.pre-hx29-20261213,
# IDENTITY.json.pre-hx29-20261213. Rollback: cp bin/astral.4dfa4c4c bin/astral; cp run.sh.pre-hx29-20261213 run.sh;
# cp IDENTITY.json.pre-hx29-20261213 IDENTITY.json; sudo -n /usr/bin/systemctl restart openclaw-qwen38-next.service
# usage (from $LAB): bash scratch/q4_deploy_hx29.sh > runs/q4/deploy_hx29.txt 2>&1
set -eu
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
P=/home/hhtele/qwen4-prod; PROD=openclaw-qwen38-next.service
NEW="$LAB/runs/q4/bin/astral-q4-c5e0b319"; VOC="$LAB/scratch/vocab_freq64k.txt"
NEW_SHA=871f3d4e3720edb8; VOC_SHA=c6eef9bf1c8b7a05; OLD_SHA=53a673873a0cd6f2781737e4321d178b71efeedea55d26c1ed36ff016839bdb7
cd "$P"
[ "$(sha256sum bin/astral | cut -d' ' -f1)" = "$OLD_SHA" ] || { echo "prod binary is not 4dfa4c4"; exit 1; }
[ "$(sha256sum "$NEW" | cut -c1-16)" = "$NEW_SHA" ] || { echo "new binary sha mismatch"; exit 1; }
[ "$(sha256sum "$VOC" | cut -c1-16)" = "$VOC_SHA" ] || { echo "vocab sha mismatch"; exit 1; }
for f in bin/astral.4dfa4c4c run.sh.pre-hx29-20261213 IDENTITY.json.pre-hx29-20261213 draft_vocab_freq64k.txt; do [ -e "$f" ] && { echo "$f exists"; exit 1; }; done
guard > /dev/null 2>&1 || { echo "guard rc=3 before"; exit 3; }
cp -p bin/astral bin/astral.4dfa4c4c; cp -p run.sh run.sh.pre-hx29-20261213; cp -p IDENTITY.json IDENTITY.json.pre-hx29-20261213
cp "$VOC" draft_vocab_freq64k.txt.tmp && mv draft_vocab_freq64k.txt.tmp draft_vocab_freq64k.txt
cp "$NEW" bin/astral.new && chmod 755 bin/astral.new && mv bin/astral.new bin/astral
python3 -IB - "$P" <<'PY'
import hashlib, json, os, sys
P = sys.argv[1]
s = open(P + "/run.sh").read()
anchor = "export ASTRAL_Q4_PARK=3400 ASTRAL_CLAMP_MAX_TOKENS=1\n"
assert s.count(anchor) == 1 and "ASTRAL_Q4_DRAFT_VOCAB" not in s
s = s.replace(anchor, anchor + 'export ASTRAL_Q4_IQ_MRX=1 ASTRAL_Q4_TOPK_SEG=1 ASTRAL_Q4_DRAFT_ATTN2=1 ASTRAL_Q4_DRAFT_VOCAB="$P/draft_vocab_freq64k.txt"\n')
c = "# 2026-12-13 (v3.0.418): 4dfa4c4 adds usage.prompt_tokens_details.cached_tokens."
assert s.count(c) == 1
s = s.replace(c, "# 2026-12-13 (v3.0.423, HX29 PASS): fork c5e0b31 + IQ_MRX, TOPK_SEG, DRAFT_ATTN2 (same output bits) and DRAFT_VOCAB (the draft\n"
              "# scores 65,569 LM head rows; output unchanged): decode about 10-20% faster. Rollback: cp bin/astral.4dfa4c4c bin/astral;\n"
              "# cp run.sh.pre-hx29-20261213 run.sh; cp IDENTITY.json.pre-hx29-20261213 IDENTITY.json; restart.\n" + c, 1)
open(P + "/run.sh.tmp", "w").write(s); os.chmod(P + "/run.sh.tmp", 0o755); os.replace(P + "/run.sh.tmp", P + "/run.sh")
sha = lambda f: hashlib.sha256(open(f, "rb").read()).hexdigest()
old = json.load(open(P + "/IDENTITY.json"))
prev = {k: old[k] for k in ("fork", "binary_sha256", "run_sha256")}
prev["rollback"] = ("cp bin/astral.4dfa4c4c bin/astral; cp run.sh.pre-hx29-20261213 run.sh; cp IDENTITY.json.pre-hx29-20261213 IDENTITY.json; "
                    "sudo -n /usr/bin/systemctl restart openclaw-qwen38-next.service")
prev["previous"] = old["previous"]
new = dict(old)
new.update(source="CodexGame lab v3.0.423 (HX29 PASS: HT1-HT4; deploy config v3.0.406 + L1 windows 2a-4)",
           fork="lkyprogramer/inkling-4090-engine q4-m0 c5e0b31", binary_sha256=sha(P + "/bin/astral"), run_sha256=sha(P + "/run.sh"),
           updated="2026-12-13 (v3.0.423, L1 decode opt-ins)",
           env_added="ASTRAL_Q4_IQ_MRX=1 ASTRAL_Q4_TOPK_SEG=1 ASTRAL_Q4_DRAFT_ATTN2=1 ASTRAL_Q4_DRAFT_VOCAB=$P/draft_vocab_freq64k.txt (after ASTRAL_Q4_PARK=3400 ASTRAL_CLAMP_MAX_TOKENS=1, v3.0.417)",
           draft_vocab_sha256=sha(P + "/draft_vocab_freq64k.txt"), previous=prev)
open(P + "/IDENTITY.json.tmp", "w").write(json.dumps(new, indent=1)); os.replace(P + "/IDENTITY.json.tmp", P + "/IDENTITY.json")
print("run.sh", new["run_sha256"][:16], "binary", new["binary_sha256"][:16])
PY
sh -n run.sh
sudo -n /usr/bin/systemctl restart "$PROD"; echo "restart rc=$? $(date -u +%T)"
up=1; for _ in $(seq 1 180); do curl -sf 127.0.0.1:18343/health > /dev/null && { up=0; break; }; sleep 1; done
echo "health up=$up $(date -u +%T) $(systemctl is-active "$PROD")"
journalctl -u "$PROD" --since "-4 min" --no-pager 2>/dev/null | grep -E "loaded|proposing|error|panic" | cut -c1-260 | tail -4
guard > /dev/null 2>&1 && echo "guard unchanged" || echo "guard rc=3 after"
