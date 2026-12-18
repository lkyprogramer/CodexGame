#!/usr/bin/env bash
# XM-02, Strata part (xm00_contract.json with XM-00d): Qwen4 UD-Q4_K_M E3 on Strata 0.2.26 through tools/xm/strata/strata_xm.py,
# committed before it runs.
#   0. work dir of links (bin, trunk.gguf, pack, expert-profile.bin, ple.gguf) and the asset manifest (sha256 of the
#      package files, the trunk view, the pack, the profile and the PLE shard; its own sha256 is the asset identity);
#   1. smoke: the 1 KiB prompt with 8 new tokens, output discarded; a failure stops here (BLOCKED);
#   2. E3 with profile qwen4/strata/ud-q4km, 5 rounds, nothing else on the card.
# guard before and after each phase (exit 3 = stop and notify).  usage: xm02_strata_run.sh
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd) || exit 1
COMMIT=119f81f2eff98c9a4516fe563c90cb51ff9fd9f3; PROF=qwen4/strata/ud-q4km; XB="$TOOLS/xm/strata/strata_xm.py"
SW="$LAB/ext/strata-0.2.26-work"; SB="$LAB/ext/strata-0.2.26/unpacked"
PLE="$MODELS/qwen4/unsloth-qwen4-35b-a3b-gguf@85a5118/UD-Q4_K_M/Qwen4-35B-A3B-UD-Q4_K_M-00002-of-00002.gguf"
TOK="$MODELS/qwen4/qwen-qwen4-35b-a3b@849378c/tokenizer-compat/tokenizer.json"
PY="$LAB/venv-convert/bin/python"; PLAN="$TOOLS/xm/v1"; CORPUS="$LAB/runs/xm/corpus_v1"
O="$LAB/runs/xm/xm02_strata_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" && echo "$O" > "$LAB/runs/xm/LATEST_XM02_STRATA" || exit 1
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$O/STATUS"; }
[ -x "$XB" ] || chmod +x "$XB" || { log "wrapper not executable"; exit 1; }
guard > "$O/guard_before.txt" 2>&1 || { log "guard rc=3"; exit 3; }
W="$O/work"; mkdir -p "$W" && ln -s "$SB" "$W/bin" && ln -s "$SW/qwen4-35b-a3b-trunk40.gguf" "$W/trunk.gguf" && ln -s "$SW/pack-trunk40" "$W/pack" \
  && ln -s "$SW/expert-profile.bin" "$W/expert-profile.bin" && ln -s "$PLE" "$W/ple.gguf" || { log "work dir failed"; exit 1; }
( cd "$W" && find -L bin pack -type f | LC_ALL=C sort | xargs sha256sum && sha256sum trunk.gguf expert-profile.bin ple.gguf ) > "$O/assets.sha256" \
  || { log "asset hash failed"; exit 1; }
ASHA=$(sha256sum "$O/assets.sha256" | cut -c1-64)
{ sha256sum "$XB" "$TOK" "$TOOLS/xm/xm02_strata_run.sh" "$TOOLS/xm/xm_run.py" "$TOOLS/xm/xm.py" "$TOOLS/xm/xm00_contract.json" "$PLAN/plan.json";
  echo "assets $ASHA"; echo "commit $COMMIT"; date -u +%FT%TZ; } > "$O/identity.txt"
log "assets $ASHA"

# 1. smoke
"$PY" -I "$TOOLS/xm/xm_run.py" jobs "$PLAN" "$CORPUS" "$TOK" "$O/smoke_all.jobs.jsonl" --suite e3 --profile "$PROF" > "$O/smoke_jobs.log" 2>&1 || { log "jobs failed"; exit 1; }
"$PY" -I - "$O" "$XB" "$W" "$TOK" "$ASHA" "$COMMIT" "$PROF" "$TOOLS/xm/xm00_contract.json" > "$O/smoke.log" 2>&1 <<'E'
import hashlib, json, os, subprocess, sys
o, xb, work, tok, asha, commit, prof, contract = sys.argv[1:]
j = min((json.loads(l) for l in open(o + "/smoke_all.jobs.jsonl")), key=lambda j: len(j["ids"]))
j["decode_tokens"] = 8
open(o + "/smoke.jobs.jsonl", "w").write(json.dumps(j) + "\n")
sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
penv = json.load(open(contract))["profiles"][prof]["env"]
env = {k: v for k, v in os.environ.items() if not k.startswith(("ASTRAL_", "XM_"))}
env.update(penv)
env.update({"XM_ENGINE_COMMIT": commit, "XM_BINARY_SHA256": sha(xb), "XM_MODEL_ID": penv["XM_MODEL"], "XM_ASSET_SHA256": asha,
            "XM_PROFILE": prof, "XM_TOKENIZER_SHA256": sha(tok)})
rc = subprocess.run([xb, "xm-score", work, o + "/smoke.jobs.jsonl", o + "/smoke.discard.jsonl"], env=env).returncode
if rc == 0:
    r = json.loads(open(o + "/smoke.discard.jsonl").readline())
    print("smoke", j["item"], "tokens", len(j["ids"]), r["strata"], r["output_ids"])
sys.exit(rc)
E
c=$?; log "smoke rc=$c $(tail -1 "$O/smoke.log" | cut -c1-300)"
rm -f "$O/smoke.discard.jsonl" "$O/smoke_all.jobs.jsonl"
[ $c = 0 ] || { log "BLOCKED: strata generate failed on the 1 KiB prompt"; exit 1; }
guard > "$O/guard_smoke.txt" 2>&1 || { log "guard rc=3"; exit 3; }

# 2. E3
"$PY" -I "$TOOLS/xm/xm_run.py" run "$PLAN" "$CORPUS" "$TOK" "$W" "$XB" "$O/e3.jsonl" --suite e3 --profile "$PROF" \
  --commit "$COMMIT" --asset-sha "$ASHA" --rounds 5 > "$O/e3.log" 2>&1
log "e3 rc=$? $(tail -1 "$O/e3.log")"
guard > "$O/guard_after.txt" 2>&1 || { log "guard rc=3"; exit 3; }
log DONE
