#!/usr/bin/env bash
# XM-02, llama.cpp part (xm00_contract.json with XM-00c): Qwen4 UD-Q4_K_M on the v1 plan with xm-llama-score
# (tools/xm/llama), committed before it runs.
#   0. asset manifest: sha256 of both GGUF shards (names and hashes), its own sha256 is the asset identity;
#   1. memory probe: the longest E1 job alone, output discarded, peak card memory sampled; a failure stops here
#      (XM-00d may change only --n-cpu-moe before any result);
#   2. E1 (exact per-token loss over the whole vocabulary) with profile qwen4/llamacpp/ud-q4km; xm_run.py verifies;
#   3. E3 with the same profile, 5 rounds, nothing else on the card.
# guard before and after each phase (exit 3 = stop and notify).  usage: xm02_llama_run.sh SCORER
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd) || exit 1
XB=${1:?scorer executable}; COMMIT=1579b02545274244eb159d204218d8dfab37baf0; PROF=qwen4/llamacpp/ud-q4km
D="$MODELS/qwen4/unsloth-qwen4-35b-a3b-gguf@85a5118/UD-Q4_K_M"; M="$D/Qwen4-35B-A3B-UD-Q4_K_M-00001-of-00002.gguf"
TOK="$MODELS/qwen4/qwen-qwen4-35b-a3b@849378c/tokenizer-compat/tokenizer.json"
PY="$LAB/venv-convert/bin/python"; PLAN="$TOOLS/xm/v1"; CORPUS="$LAB/runs/xm/corpus_v1"
O="$LAB/runs/xm/xm02_llama_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" && echo "$O" > "$LAB/runs/xm/LATEST_XM02_LLAMA" || exit 1
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$O/STATUS"; }
[ -x "$XB" ] || { log "missing scorer"; exit 1; }
guard > "$O/guard_before.txt" 2>&1 || { log "guard rc=3"; exit 3; }
( cd "$D" && sha256sum Qwen4-35B-A3B-UD-Q4_K_M-00001-of-00002.gguf Qwen4-35B-A3B-UD-Q4_K_M-00002-of-00002.gguf ) > "$O/assets.sha256" || { log "asset hash failed"; exit 1; }
ASHA=$(sha256sum "$O/assets.sha256" | cut -c1-64)
{ sha256sum "$XB" "$TOK" "$TOOLS/xm/xm02_llama_run.sh" "$TOOLS/xm/xm_run.py" "$TOOLS/xm/xm.py" "$TOOLS/xm/xm00_contract.json" "$PLAN/plan.json" \
    "$TOOLS/xm/llama/xm_llama_score.cpp" "$TOOLS/xm/llama/CMakeLists.txt"; echo "assets $ASHA"; echo "commit $COMMIT"; date -u +%FT%TZ; } > "$O/identity.txt"
log "assets $ASHA"

# 1. memory probe
"$PY" -I "$TOOLS/xm/xm_run.py" jobs "$PLAN" "$CORPUS" "$TOK" "$O/probe_all.jobs.jsonl" --suite e1 --profile "$PROF" > "$O/probe_jobs.log" 2>&1 || { log "jobs failed"; exit 1; }
"$PY" -I - "$O" "$XB" "$M" "$TOK" "$ASHA" "$COMMIT" "$PROF" "$TOOLS/xm/xm00_contract.json" > "$O/probe.log" 2>&1 <<'E'
import hashlib, json, os, subprocess, sys
o, xb, model, tok, asha, commit, prof, contract = sys.argv[1:]
jobs = [json.loads(l) for l in open(o + "/probe_all.jobs.jsonl")]
j = max(jobs, key=lambda j: len(j["ids"]))
open(o + "/probe.jobs.jsonl", "w").write(json.dumps(j) + "\n")
sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
penv = json.load(open(contract))["profiles"][prof]["env"]
env = {k: v for k, v in os.environ.items() if not k.startswith(("ASTRAL_", "XM_"))}
env.update(penv)
env.update({"XM_ENGINE_COMMIT": commit, "XM_BINARY_SHA256": sha(xb), "XM_MODEL_ID": penv["XM_MODEL"], "XM_ASSET_SHA256": asha,
            "XM_PROFILE": prof, "XM_TOKENIZER_SHA256": sha(tok)})
print("probe item", j["item"], "tokens", len(j["ids"]), flush=True)
smi = subprocess.Popen(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits", "-lms", "500"], stdout=open(o + "/probe_mem.txt", "w"))
try:
    rc = subprocess.run([xb, "xm-score", model, o + "/probe.jobs.jsonl", o + "/probe.discard.jsonl"], env=env).returncode
finally:
    smi.terminate()
    smi.wait()
mem = [int(x) for x in open(o + "/probe_mem.txt").read().split() if x.isdigit()]
print("probe rc", rc, "peak MiB", max(mem) if mem else None)
sys.exit(rc)
E
c=$?; log "probe rc=$c $(tail -1 "$O/probe.log")"
rm -f "$O/probe.discard.jsonl" "$O/probe_all.jobs.jsonl"
[ $c = 0 ] || { log "BLOCKED: the memory probe failed; XM-00d may change only --n-cpu-moe"; exit 1; }
guard > "$O/guard_probe.txt" 2>&1 || { log "guard rc=3"; exit 3; }

# 2. E1, 3. E3
"$PY" -I "$TOOLS/xm/xm_run.py" run "$PLAN" "$CORPUS" "$TOK" "$M" "$XB" "$O/e1.jsonl" --suite e1 --profile "$PROF" \
  --commit "$COMMIT" --asset-sha "$ASHA" > "$O/e1.log" 2>&1
log "e1 rc=$? $(tail -1 "$O/e1.log")"
guard > "$O/guard_e1.txt" 2>&1 || { log "guard rc=3"; exit 3; }
"$PY" -I "$TOOLS/xm/xm_run.py" run "$PLAN" "$CORPUS" "$TOK" "$M" "$XB" "$O/e3.jsonl" --suite e3 --profile "$PROF" \
  --commit "$COMMIT" --asset-sha "$ASHA" --rounds 5 > "$O/e3.log" 2>&1
log "e3 rc=$? $(tail -1 "$O/e3.log")"
guard > "$O/guard_after.txt" 2>&1 || { log "guard rc=3"; exit 3; }
log DONE
