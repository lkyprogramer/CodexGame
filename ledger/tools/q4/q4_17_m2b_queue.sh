#!/usr/bin/env bash
# Queue 2026-12-07g: Q4-17 M2b (v3.0.245; contract in docs/07_tasks.md, Q4-17 card, "M2b 合同"). Every gate is checked
# by tools/q4/q4_17_m2b_check.py from what this queue writes; nothing here decides.
# F = fork 74605e1f (sha256 584eb444...; Q4-17d draft Q8_0, Q4-17e weight arena, Q4-17f shared modules + draft arena),
# A = M2a's binary astral-q4-3f825885 (sha256 c8155032...). Arms, all ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8
# ASTRAL_Q4_KV=fp8 (M2a's k), DFlash2 (cb9d9b2) attached:
#   k    on A (the reference)     ka   k + ASTRAL_Q4_ARENA=1 on F (BF16 draft)
#   kad  ka + ASTRAL_Q4_DRAFT=q8 on F (the M2b configuration)
# Inputs (sha256 checked before anything runs): queue 2026-12-07a's a1 a2 a3 l; M2a's T17 docs and its L_<L>_k.json
# (the plain tokens of A, arm k, no draft); XB-01's inputs (manifest a4361ba5...).
#   K  F selftest
#   S  a1 a2 a3 l, qwen4-spec --n 192: k on A, ka and kad on F
#   L  doc_<L> for L 32,768 / 65,536 / 131,072 / 204,800, qwen4-spec with DFlash2 --n 256, capacity L + 2,048: kad
#   X  serve-qwen4 --draft --ctx 206848, kad: XB-01's tok_ / txt_ 163,840 and 204,800 (q4 ids), plain 1 round, spec 3
#      rounds (xb01_client.py, with text_sha256), nvidia-smi timestamped memory every 100 ms
# One GPU job at a time; guard before and after each (exit 3 stops the queue).
# usage (from $LAB): (setsid bash scratch/q4_17_m2b_queue.sh <package commit> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261207g"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q/ref"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}
F="$LAB/runs/q4/bin/astral-q4-74605e1f"; A="$LAB/runs/q4/bin/astral-q4-3f825885"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; DR="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
Q7A="$LAB/runs/queue_20261207a"; Q7E="$LAB/runs/queue_20261207e"; XI="$LAB/runs/q4/xb01_inputs"
cd "$LAB" || exit 1
log "package $PC; F 74605e1f; A 3f825885"
sha() { sha256sum "$1" | cut -d' ' -f1; }
chk() { [ "$(sha "$1")" = "$2" ] || { log "sha256 mismatch: $1"; exit 1; }; }
chk "$F" 584eb44487b005b41f696a7aea793ed9908fec765fdc8bfae3019afd81cff4df
chk "$A" c8155032aa0f8e037f5446035cda8c84f826b917518b60bcf257c3b4050b75af
chk "$Q7A/a1.ids" 9b9722fed2b79a4a6010c9306f6324bbd20aa8b159bd33fe3c4d8a95ba3a2cba
chk "$Q7A/a2.ids" 2d01b76070bf0e270e447f23aa6cfa1ffff89b81c59826972aeecf29cfea98d5
chk "$Q7A/a3.ids" 3d861cf9a31bc4208b908a857ff1016c7406ce1cb3fdf8edf595a4a5e6374035
chk "$Q7A/l.ids" f56b0eab13532ee6972d514f8f59973ec9b6f0505852f14604fb61aab197167e
chk "$Q7E/doc_32768.ids" f48406dd516f836a3a7725dc0be5cb5b99ff5550e7ca66b4fa72ea8d540203f3
chk "$Q7E/doc_65536.ids" 01ca119ef36edb1b0fc2bb1c53c7cbef4c9268c61bf0b86f619dfe2b7bf4c8d5
chk "$Q7E/doc_131072.ids" 2778e85b21bb0628d67ae313531cd2a53b828dd276d40c2b279045c4c2f73e37
chk "$Q7E/doc_204800.ids" d2a9fc16bab3bdbe4e6053ac0f9a64fbc33804d425244288fc1932d74e91ea4a
chk "$Q7E/L_32768_k.json" d637d0ac2ab86d69234d9b0c55040678e565937fe83050537c3ae9d37380223a
chk "$Q7E/L_65536_k.json" e154a296555a348c0d21d6c7582e0298bdbaeeb43eafbd658df079d17c904c1e
chk "$Q7E/L_131072_k.json" 405eff72572fd13d4747b5e35816c4919b8564aac4e6f19788f3a87337d2cc54
chk "$Q7E/L_204800_k.json" 4e625b2a0cfabda6ada23b0410643d0cf5e6e5dbafc4ff8033b68352e1988320
chk "$XI/manifest.json" a4361ba53617e3fdd32d728d6f6cf26bff0578c0dcf0fb300e0eb1beeb7a57f9
python3 -I -c 'import hashlib,json,os,sys
d=sys.argv[1]; m=json.load(open(os.path.join(d,"manifest.json")))
bad=[n for n,v in m["files"].items() if hashlib.sha256(open(os.path.join(d,n),"rb").read()).hexdigest()!=v["sha256"]]
sys.exit(1 if bad or len(m["files"])!=32 else 0)' "$XI" || { log "xb01 inputs do not match their manifest"; exit 1; }
for p in a1 a2 a3 l; do cp "$Q7A/$p.ids" "$Q/$p.ids" || { log "ids copy failed"; exit 1; }; done
for L in 32768 65536 131072 204800; do cp "$Q7E/doc_$L.ids" "$Q/" && cp "$Q7E/L_${L}_k.json" "$Q/ref/" || { log "copy failed"; exit 1; }; done
sha256sum "$F" "$A" "$Q"/*.ids "$Q"/ref/*.json "$XI/manifest.json" > "$Q/inputs.sha256"
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX ASTRAL_Q4_PROFILE ASTRAL_Q4_DENSE_KEEP ASTRAL_Q4_ARENA ASTRAL_Q4_DRAFT ASTRAL_SPEC_LOG ASTRAL_SAMPLE
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
K="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8"
armenv() { case $1 in ka) echo "$K ASTRAL_Q4_ARENA=1" ;; kad) echo "$K ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8" ;; k) echo "$K" ;; *) echo "" ;; esac; }
busy() { local used; used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -ge 1024 ] && { log "$1 rc=98: GPU busy ($used MiB used)"; return 0; }; return 1; }
run() {  # tag, stem, arm, binary, astral words...
  local tag=$1 stem=$2 arm=$3 bin=$4 S c; shift 4
  busy "$tag" && { echo 98 > "$Q/$stem.rc"; return; }
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  env $(armenv "$arm") timeout 3600 "$bin" "$@" > "$Q/$stem.log" 2>&1; c=$?
  kill $S 2>/dev/null; wait $S 2>/dev/null
  echo "$c" > "$Q/$stem.rc"
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(tail -1 "$Q/$stem.log" | cut -c1-200)"
  g "$stem"
}
g before
run "K selftest" K_selftest - "$F" selftest
for p in a1 a2 a3 l; do
  run "S $p k A" "S_${p}_k" k "$A" qwen4-spec "$M" "$DR" "$Q/S_${p}_k" --n 192 @"$Q/$p.ids"
  run "S $p ka" "S_${p}_ka" ka "$F" qwen4-spec "$M" "$DR" "$Q/S_${p}_ka" --n 192 @"$Q/$p.ids"
  run "S $p kad" "S_${p}_kad" kad "$F" qwen4-spec "$M" "$DR" "$Q/S_${p}_kad" --n 192 @"$Q/$p.ids"
done
for L in 32768 65536 131072 204800; do
  run "L $L kad" "L_${L}_kad" kad "$F" qwen4-spec "$M" "$DR" "$Q/L_${L}_kad" --n 256 --capacity $((L + 2048)) @"$Q/doc_$L.ids"
done
python3 -I -c 'import json,sys
out = sys.argv[1]; xi = sys.argv[2]; c = []
for L in (163840, 204800):
    for m in ("tok", "txt"):
        c.append({"tag": "%s%d.plain" % (m, L), "ids": "%s/%s_%d.q4.ids" % (xi, m, L), "speculative": False, "max_tokens": 256, "rounds": 1})
        c.append({"tag": "%s%d.spec" % (m, L), "ids": "%s/%s_%d.q4.ids" % (xi, m, L), "speculative": True, "max_tokens": 256, "rounds": 3})
json.dump(c, open(out, "w"), indent=0)' "$Q/X.cases.json" "$XI"
if busy "X"; then echo 98 > "$Q/X.rc"; else
  nvidia-smi --query-gpu=timestamp,memory.used --format=csv,noheader,nounits -lms 100 > "$Q/X.smi.csv" 2>/dev/null &
  S=$!
  env $(armenv kad) ASTRAL_REQUEST_LOG="$Q/X.reqlog.jsonl" "$F" serve-qwen4 "$M" --draft "$DR" --ctx 206848 --host 127.0.0.1 --port 8811 > "$Q/X.serve.log" 2>&1 &
  SP=$!
  up=1; for _ in $(seq 1 200); do curl -sf localhost:8811/health > /dev/null && { up=0; break; }; kill -0 $SP 2>/dev/null || break; sleep 2; done
  if [ $up = 0 ]; then
    log "X up: $(grep -m1 "serving" "$Q/X.serve.log" | cut -c1-200)"
    timeout 7200 python3 -I scratch/xb01_client.py http://localhost:8811 "$Q/X.cases.json" "$Q/X.jsonl" 2> "$Q/X.client.err"
    log "X: $(python3 -I -c 'import json,sys; r=[json.loads(l) for l in open(sys.argv[1])]; print(len(r), "requests,", sum(x.get("status")==200 for x in r), "ok")' "$Q/X.jsonl" 2>&1)"
    echo 0 > "$Q/X.rc"
  else log "X: server did not come up: $(tail -2 "$Q/X.serve.log" | tr '\n' ' ' | cut -c1-300)"; echo 1 > "$Q/X.rc"; fi
  kill $SP 2>/dev/null; wait $SP 2>/dev/null; kill $S 2>/dev/null; wait $S 2>/dev/null
  log "X peak $(cut -d, -f2 "$Q/X.smi.csv" | sort -n | tail -1) MiB"
  g X
fi
g after
python3 -I scratch/q4_17_m2b_check.py "$Q" > "$Q/m2b_check.txt" 2>&1
log "check: $(tail -1 "$Q/m2b_check.txt")"
log "QUEUE_DONE"
