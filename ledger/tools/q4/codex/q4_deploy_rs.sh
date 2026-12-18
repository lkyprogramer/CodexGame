#!/usr/bin/env bash
# Deploy the Responses route (v3.0.456) to ~/qwen4-prod: fork 0e7e070 binary (009a130 + POST /v1/responses, GET /v1/codex/models and the
# parse_call close-tag fix; engine and kernels unchanged) + ASTRAL_RESPONSES=1 ASTRAL_CODEX_CATALOG="$P/codex_catalog.json" on top of
# the v3.0.455 run.sh. Gate: R1 CPU tests + R2 codex exec A2-A5 on the lab server (v3.0.456). Files only: production stays STOPPED
# (user, 2026-12-15: until told to restore). Backups: bin/astral.009a130a, run.sh.pre-rs-20261216, IDENTITY.json.pre-rs-20261216.
# Rollback: cp bin/astral.009a130a bin/astral; cp run.sh.pre-rs-20261216 run.sh; cp IDENTITY.json.pre-rs-20261216 IDENTITY.json
# usage (from $LAB): bash scratch/rs/q4_deploy_rs.sh > runs/q4/deploy_rs.txt 2>&1
set -eu
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service
NEW="$LAB/runs/q4/bin/astral-q4-0e7e0707"; CAT="$LAB/runs/q4/rs/serve/catalog.json"
NEW_SHA=665c8abbe315faf1b374c8a703234f1c08da4e9afb7fee0d4b4d6a1a59e54d8c; OLD_SHA=6b21db9433dee01577ae04b407cd380349cacd90a861636aad3f4f2ffb1ea096
cd "$P"
[ "$(sha256sum "$NEW" | cut -d' ' -f1)" = "$NEW_SHA" ] || { echo "new binary sha mismatch"; exit 1; }
guard > /dev/null 2>&1 || { echo "guard rc=3 before"; exit 3; }
[ "$(systemctl is-active "$PROD")" = inactive ] || { echo "production is not stopped"; exit 1; }
[ "$(sha256sum bin/astral | cut -d' ' -f1)" = "$OLD_SHA" ] || { echo "prod binary is not 009a130"; exit 1; }
for f in bin/astral.009a130a run.sh.pre-rs-20261216 IDENTITY.json.pre-rs-20261216 codex_catalog.json; do [ -e "$f" ] && { echo "$f exists"; exit 1; }; done
cp -p bin/astral bin/astral.009a130a; cp -p run.sh run.sh.pre-rs-20261216; cp -p IDENTITY.json IDENTITY.json.pre-rs-20261216
cp "$CAT" codex_catalog.json.tmp && mv codex_catalog.json.tmp codex_catalog.json
cp "$NEW" bin/astral.new && chmod 755 bin/astral.new && mv bin/astral.new bin/astral
python3 -IB - "$P" <<'PY'
import hashlib, json, os, sys
P = sys.argv[1]
s = open(P + "/run.sh").read()
anchor = 'export ASTRAL_Q4_LOOKUP=8\n'
assert s.count(anchor) == 1 and "ASTRAL_RESPONSES" not in s
s = s.replace(anchor, anchor + 'export ASTRAL_RESPONSES=1 ASTRAL_CODEX_CATALOG="$P/codex_catalog.json"\n')
c = "# 2026-12-16 (v3.0.455, P0 pi A/B):"
assert s.count(c) == 1
s = s.replace(c, "# 2026-12-16 (v3.0.456, Responses for Codex): fork 0e7e070 + ASTRAL_RESPONSES=1 ASTRAL_CODEX_CATALOG (POST /v1/responses,\n"
              "# GET /v1/codex/models; engine unchanged). Rollback: cp bin/astral.009a130a bin/astral; cp run.sh.pre-rs-20261216 run.sh;\n"
              "# cp IDENTITY.json.pre-rs-20261216 IDENTITY.json; restart.\n" + c, 1)
open(P + "/run.sh.tmp", "w").write(s); os.chmod(P + "/run.sh.tmp", 0o755); os.replace(P + "/run.sh.tmp", P + "/run.sh")
sha = lambda f: hashlib.sha256(open(f, "rb").read()).hexdigest()
old = json.load(open(P + "/IDENTITY.json"))
prev = {k: old[k] for k in ("fork", "binary_sha256", "run_sha256")}
prev["rollback"] = ("cp bin/astral.009a130a bin/astral; cp run.sh.pre-rs-20261216 run.sh; cp IDENTITY.json.pre-rs-20261216 IDENTITY.json; "
                    "(restart if running)")
prev["previous"] = old["previous"]
new = dict(old)
new.update(source="CodexGame lab v3.0.456 (Responses for Codex; v3.0.455 + POST /v1/responses and GET /v1/codex/models)",
           fork="lkyprogramer/inkling-4090-engine q4-m0 0e7e070", binary_sha256=sha(P + "/bin/astral"), run_sha256=sha(P + "/run.sh"),
           catalog_sha256=sha(P + "/codex_catalog.json"),
           updated="2026-12-16 (v3.0.456, ASTRAL_RESPONSES=1)",
           env_added='ASTRAL_RESPONSES=1 ASTRAL_CODEX_CATALOG="$P/codex_catalog.json" (after ASTRAL_Q4_LOOKUP=8)', previous=prev)
open(P + "/IDENTITY.json.tmp", "w").write(json.dumps(new, indent=1)); os.replace(P + "/IDENTITY.json.tmp", P + "/IDENTITY.json")
print("run.sh", new["run_sha256"][:16], "binary", new["binary_sha256"][:16], "catalog", new["catalog_sha256"][:16])
PY
sh -n run.sh
echo "production $(systemctl is-active "$PROD") (left stopped); binary $(sha256sum bin/astral | cut -c1-16); RESPONSES lines $(grep -c '^export ASTRAL_RESPONSES=1 ' run.sh)"
guard > /dev/null 2>&1 && echo "guard unchanged" || echo "guard rc=3 after"
