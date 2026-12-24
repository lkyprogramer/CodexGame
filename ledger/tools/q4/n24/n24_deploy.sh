#!/usr/bin/env bash
# Deploy v3.0.508 to ~/qwen4-prod: the fork binary astral-q4-2e0310c5 (main 2e0310c, pushed), seven switches (first of two close prefix
# ends, three verify fusions, three draft kernels), the draft in six bits instead of eight, and the draft retrained on 2026-12-24 in
# draft/dflash2-ft-d2f2892f (gates and the real-client HTTP gate of v3.0.507). User go 2026-12-24, together with the restart: production has
# been stopped since 11:15:47 UTC and is started here. Checks the process: binary, draft directory, environment (the one the old run.sh gives,
# with the changes above), the lines of the server log. If one of these fails, the old files are put back and the old version is started.
# Then rs_prodchk.sh through nginx and p0d_http_check.py on the engine port.
# Backups: bin/astral.3926366e, run.sh.pre-n24-20261224, IDENTITY.json.pre-n24-20261224 (run.sh names the draft, so it brings the old one back).
# Rollback: sudo -n /usr/bin/systemctl stop openclaw-qwen38-next.service; cp bin/astral.3926366e bin/astral;
#   cp run.sh.pre-n24-20261224 run.sh; cp IDENTITY.json.pre-n24-20261224 IDENTITY.json; sudo -n /usr/bin/systemctl start openclaw-qwen38-next.service
# usage (from $LAB): bash scratch/n24/n24_deploy.sh > runs/q4/deploy_n24.txt 2>&1
set -eu
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
export LC_ALL=C
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service; NEW="$LAB/runs/q4/bin/astral-q4-2e0310c5"; G="$LAB/runs/q4/n24/pub/http.txt"; T3="$LAB/runs/q4/n24/t3"
NEW_SHA=0b8e26bc29e286d2adc38e12c5cb5d95d7f156175153e9f339118bff9028ecf9; OLD_SHA=e05c3391c7c5d4b2b81190d4ca06ef25b2747cd920b73847504a06d088e89f56
DRAFT="$P/draft/dflash2-ft-d2f2892f"; DRAFT_SHA=d2f2892fc7d5f63ee0b3789d3a82c6aeb5335bf3ea768f186c9e97ea7fa19189; OLD_DRAFT="$P/draft/dflash2-ft-0bcffd1d"
SW="ASTRAL_Q4_ATTN_FUSE=1 ASTRAL_Q4_DRAFT_ATTN_TC=1 ASTRAL_Q4_DRAFT_FUSE=1 ASTRAL_Q4_DRAFT_PAR=1 ASTRAL_Q4_GDN_FUSE=1 ASTRAL_Q4_IDX_FUSE=1 ASTRAL_Q4_PREFIX_FIRST=1"
SL="$HOME/strata-0.2.3/run-iq3xxs.out"   # the unit's output file
sha() { sha256sum "$1" | cut -d' ' -f1; }
grep -q "$NEW_SHA" "$G" && grep -q "$DRAFT_SHA" "$G" && grep -q "http gate rc=0" "$G" && [ "$(grep -c PASS "$G")" = 11 ] && [ "$(grep -c FAIL "$G" || true)" = 0 ] || { echo "HTTP gate not passed"; exit 1; }
cd "$P"
[ "$(sha "$NEW")" = "$NEW_SHA" ] || { echo "new binary sha mismatch"; exit 1; }
[ "$(sha "$T3/model.safetensors")" = "$DRAFT_SHA" ] && cmp -s "$T3/config.json" "$OLD_DRAFT/config.json" || { echo "draft mismatch"; exit 1; }
[ "$(sha bin/astral)" = "$OLD_SHA" ] || { echo "prod binary is not 3926366"; exit 1; }
bash "$LAB/pkg/tools/driver_guard.sh" check "$LAB/evidence/driver-baseline.txt" > /dev/null 2>&1 || { echo "guard rc=3 before"; exit 3; }
for f in bin/astral.3926366e run.sh.pre-n24-20261224 IDENTITY.json.pre-n24-20261224 "$DRAFT"; do [ -e "$f" ] && { echo "$f exists"; exit 1; }; done
[ "$(grep -c '^# 2026-12-24 (v3.0.506' run.sh)" = 1 ] && [ "$(grep -c '^export ASTRAL_Q4_SPEC_SAMPLE_LEAD=0$' run.sh)" = 1 ] && [ "$(grep -c '^D="$P/draft/dflash2-ft-0bcffd1d"$' run.sh)" = 1 ] \
  && [ "$(grep -c '^export ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_DRAFT_FLOOR=0.35$' run.sh)" = 1 ] && ! grep -qE 'PREFIX_FIRST|_FUSE=1 ASTRAL_Q4_G|IDX_FUSE|GDN_FUSE|ATTN_FUSE|DRAFT_PAR|DRAFT_FUSE|ATTN_TC' run.sh || { echo "run.sh not as expected"; exit 1; }
E0=$(sed 's#^exec "$P/bin/astral".*#exec env#' run.sh | sh | grep '^ASTRAL_' | sort)
[ "$(echo "$E0" | grep -c '^ASTRAL_Q4_DRAFT=q8$')" = 1 ] || { echo "old environment not read"; exit 1; }
WANT=$( { echo "$E0" | grep -v '^ASTRAL_Q4_DRAFT=q8$'; echo ASTRAL_Q4_DRAFT=q6; printf '%s\n' $SW; } | sort)
cp -p bin/astral bin/astral.3926366e; cp -p run.sh run.sh.pre-n24-20261224; cp -p IDENTITY.json IDENTITY.json.pre-n24-20261224
mkdir -m 700 "$DRAFT"; cp "$T3/config.json" "$T3/model.safetensors" "$DRAFT/"; chmod 600 "$DRAFT"/*; sync "$DRAFT"/*
[ "$(sha "$DRAFT/model.safetensors")" = "$DRAFT_SHA" ] || { echo "draft copy differs"; exit 1; }
cp "$NEW" bin/astral.new; chmod 755 bin/astral.new; sync bin/astral.new
start() {
  sudo -n /usr/bin/systemctl start "$PROD"
  for i in $(seq 1 72); do sleep 5; curl -sf -m 3 http://127.0.0.1:18345/ready > /dev/null 2>&1 && { echo "$(date +%T) production ready after $((i*5)) s"; return 0; }; done
  echo "production not ready after 360 s"; return 1
}
back() {
  echo "ROLLBACK: $1"; sudo -n /usr/bin/systemctl stop "$PROD" || true
  cp -p bin/astral.3926366e bin/astral.new && mv bin/astral.new bin/astral; cp -p run.sh.pre-n24-20261224 run.sh; cp -p IDENTITY.json.pre-n24-20261224 IDENTITY.json
  start || true; echo "production $(systemctl is-active "$PROD"), old version"; echo DEPLOY_ROLLED_BACK; exit 1
}
if [ "$(systemctl is-active "$PROD" || true)" != inactive ]; then  # the second try: the first one put the old version back
  RL="$P/logs/requests.jsonl"
  for _ in $(seq 30); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 30; done
  [ "$idle" -ge 120 ] || { echo "request log busy (idle $idle s): not stopping production"; exit 1; }
  echo "$(date +%T) request log idle $idle s"; sudo -n /usr/bin/systemctl stop "$PROD"; echo "$(date +%T) production stopped ($(systemctl is-active "$PROD" || true))"
fi
L0=$(stat -c %s "$SL")
mv bin/astral.new bin/astral
python3 -IB - "$P" "$SW" "$DRAFT_SHA" <<'PY' || back "run.sh / IDENTITY.json not written"
import hashlib, json, os, sys
P, SW, DS = sys.argv[1:]
s = open(P + "/run.sh").read()
c, e = "# 2026-12-24 (v3.0.506", "export ASTRAL_Q4_SPEC_SAMPLE_LEAD=0\n"
d, q = 'D="$P/draft/dflash2-ft-0bcffd1d"\n', "ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8 "
assert s.count(c) == 1 and s.count(e) == 1 and s.count(d) == 1 and s.count(q) == 1
rb = "cp bin/astral.3926366e bin/astral; cp run.sh.pre-n24-20261224 run.sh; cp IDENTITY.json.pre-n24-20261224 IDENTITY.json"
s = s.replace(c, "# 2026-12-24 (v3.0.508, gates v3.0.507): fork 2e0310c + PREFIX_FIRST (the first of two close prefix ends is stored), IDX/GDN/ATTN_FUSE\n"
              "# (fewer verify launches, same bits), the draft in six bits with DRAFT_ATTN_TC, DRAFT_FUSE, DRAFT_PAR, and the draft retrained on own\n"
              "# traffic (draft/dflash2-ft-d2f2892f; private, not to be published). About 9%% less time a token.\n# Rollback: %s; restart.\n" % rb + c, 1)
s = s.replace(e, e + "".join("export %s\n" % x for x in SW.split()), 1)
s = s.replace(d, 'D="$P/draft/dflash2-ft-d2f2892f"\n', 1).replace(q, "ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q6 ", 1)
open(P + "/run.sh.tmp", "w").write(s); os.chmod(P + "/run.sh.tmp", 0o755); os.replace(P + "/run.sh.tmp", P + "/run.sh")
sha = lambda f: hashlib.sha256(open(f, "rb").read()).hexdigest()
old = json.load(open(P + "/IDENTITY.json"))
prev = {k: old[k] for k in ("fork", "binary_sha256", "run_sha256")}
prev["rollback"] = rb + "; (restart if running)"
prev["previous"] = old["previous"]
new = dict(old)
new.update(source="CodexGame lab v3.0.508 (prefix anchor, kernel fusion, six-bit retrained draft; gates v3.0.507)", fork="lkyprogramer/inkling-4090-engine main 2e0310c",
           binary_sha256=sha(P + "/bin/astral"), run_sha256=sha(P + "/run.sh"), updated="2026-12-24 (v3.0.508)",
           env_added=SW + " ASTRAL_Q4_DRAFT=q6 (was q8)", draft="draft/dflash2-ft-d2f2892f", draft_sha256=DS, rollback=prev["rollback"], previous=prev)
open(P + "/IDENTITY.json.tmp", "w").write(json.dumps(new, indent=1)); os.replace(P + "/IDENTITY.json.tmp", P + "/IDENTITY.json")
print("run.sh", new["run_sha256"][:16], "binary", new["binary_sha256"][:16], "draft", DS[:16])
PY
sh -n run.sh || back "run.sh does not parse"
start || back "not ready"
MP=$(systemctl show -p MainPID --value "$PROD")
[ "$(sha "/proc/$MP/exe")" = "$NEW_SHA" ] || back "running binary is not the new one"
tr '\0' '\n' < "/proc/$MP/cmdline" | grep -A1 -x -e --draft | tail -1 | grep -qxF "$DRAFT" || back "not running with the new draft"
E1=$(tr '\0' '\n' < "/proc/$MP/environ" | grep '^ASTRAL_' | sort)
[ "$E1" = "$WANT" ] || { diff <(echo "$WANT") <(echo "$E1") | sed "s#$HOME#~#g" || true; back "environment differs by more than the switches"; }
NL=$(tail -c +$((L0 + 1)) "$SL")
for l in 'KV pool of 5120 MiB' 'requests take turns' 'in one verify: up to 8 rows' 'drafts are drawn at 0.7 times' 'one for several conversations: true' 'the first of two ends close together is stored'; do
  [ "$(echo "$NL" | grep -c "$l")" = 1 ] || back "server log lacks: $l"
done
echo "production $(systemctl is-active "$PROD"); running binary $(sha "/proc/$MP/exe" | cut -c1-16); draft ${DRAFT#$P/}; environment: the old one, ASTRAL_Q4_DRAFT=q6 (was q8) and $SW; free $(nvidia-smi --query-gpu=memory.free --format=csv,noheader)"
bash "$LAB/pkg/tools/driver_guard.sh" check "$LAB/evidence/driver-baseline.txt" > /dev/null 2>&1 && echo "guard unchanged" || echo "guard rc=3 after"
echo "== rs_prodchk.sh (through nginx 127.0.0.1:28343; the key is never printed)"
bash "$LAB/scratch/rs/rs_prodchk.sh" || echo "rs_prodchk rc=$?"
echo "== p0d_http_check.py on the engine port 18345"
python3 -IB "$LAB/scratch/p0d/p0d_http_check.py" 127.0.0.1 18345 || echo "p0d_http_check rc=$?"
echo "panic lines since the start: $(tail -c +$((L0 + 1)) "$SL" | grep -c panick || true); free $(nvidia-smi --query-gpu=memory.free --format=csv,noheader)"
echo DEPLOY_DONE
