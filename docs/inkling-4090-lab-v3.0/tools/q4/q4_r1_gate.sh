#!/usr/bin/env bash
# Q4-18 R1: P1 gate of the continue path of prefix reuse (ASTRAL_Q4_REUSE=1). Frozen contract (v3.0.279, written before the
# runs, on spans the smokes did not use):
#   binary  F = astral-q4-07c5998f (fork 07c5998 = h7's 480d938 + Session::set_p1_prefill and qwen4-turns --score; serving
#           code as h7; built here, sha256 logged); arm h7 (spec runs + arena, q8 draft, floor 0.35)
#   T1  qwen4-turns --chain --score, draft, turns 65,536 / 69,632 / 73,728 / 77,824 / 81,920 of doc_204800, --n 256
#   T2  the same without a draft
#   T3  draft, turns 180,224 / 184,320 / 188,416 of doc_204800 (capacity from the chain, ~189.5K)
#   T4  draft, turns 98,304 / 99,328 / 100,352 / 101,376 (1,024 new tokens a turn)
#   per continue turn the new text is scored after the reused prefix (A), a cold P1 prefix (B, the reference) and a cold
#   prefix through the P0 kernels (P0: decode's arithmetic, the other accepted numerics); |delta| = per-token |NLL - B's|
#   R-a every turn's P0 replay is bitwise          R-b every turn's first token equals the cold one
#   R-c pooled mean |delta| of A <= that of P0     R-d pooled argmax agreement of A >= that of P0 - 0.005
#   R-e pooled mean (A - B) NLL <= +0.002 nats      R-f every continue turn's reuse prefill <= 25% of the cold one
#   R-g serve-qwen4 --no-draft with ASTRAL_Q4_REUSE=1: the 28 needles of G3 all found
# PASS needs R-a - R-g: then ASTRAL_Q4_REUSE=1 joins the h7 serving configuration (h7r).
# usage (from $LAB): (setsid bash scratch/q4_r1_gate.sh <package commit> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/r1_gate"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=07c5998f9eb06796af7fd31c8fca0df4fd877b06
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; F0=""
QG="$LAB/runs/queue_20261207g"; R="$LAB/runs/q4/q417f_smoke"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
log "package $PC; F $FC; starting"
git -C src/astral fetch -q "$LAB/scratch/q4r_r1.bundle" +q4-m0:refs/heads/q4-m0; sleep 2
bash scratch/q4_precheck.sh "$LAB/scratch/q4r_r1.bundle" "$FC" "$Q/precheck" > "$Q/precheck.out" 2>&1
log "precheck rc=$?: $(grep -E '^(fmt|clippy|diag)' "$Q/precheck/precheck.txt" 2>/dev/null | tr '\n' ' ')"
bash scratch/safe_io.sh || { log "timing phase: not building"; exit 1; }
B() { CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" \
      CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" nice -n 19 "$@"; }
( cd src/q4m0 && [ "$(git rev-parse HEAD)" = "$FC" ] && B cargo build --release -j 2 -p astral-cli > "$Q/build.log" 2>&1 \
    && cp -p "$LAB/build/q4m0-target/release/astral" "$F" ) || { log "build failed (build.log)"; exit 1; }
log "built $(sha256sum "$F" | cut -c1-16)"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" > /dev/null; log "page cache: read in $(( $(date +%s) - t0 )) s"
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX ASTRAL_Q4_PROFILE ASTRAL_Q4_DENSE_KEEP ASTRAL_Q4_ARENA ASTRAL_Q4_DRAFT ASTRAL_SPEC_LOG ASTRAL_SAMPLE ASTRAL_Q4_IDX_ROWS ASTRAL_Q4_SPARSE_G ASTRAL_GDN_TWOPASS ASTRAL_Q4_DENSE_MMA ASTRAL_Q4_PLE_READERS ASTRAL_Q4_EXPERTS_GGUF ASTRAL_Q4_IQ_MMA ASTRAL_Q4_AHEAD ASTRAL_Q4_AHEAD_MB ASTRAL_Q4_AHEAD_V ASTRAL_Q4_AHEAD_UP ASTRAL_Q4_FAST_SMALL ASTRAL_Q4_GRAPH ASTRAL_Q4_REUSE ASTRAL_Q4_HC_Q8 ASTRAL_GEMV_NARROW ASTRAL_GEMV_ILP ASTRAL_Q8_WARP_ROWS ASTRAL_Q4_DRAFT_FLOOR
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
E="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_ARENA=1 ASTRAL_Q4_EXPERTS_GGUF=$IQ"
run() {  # tag, stem, binary, extra env, astral words...
  local tag=$1 stem=$2 bin=$3 xe=$4 used c; shift 4
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return; }
  env $E $xe timeout 3600 "$bin" "$@" > "$Q/$stem.log" 2>&1; c=$?
  log "$tag rc=$c: $(grep -E '^qwen4-spec|rror' "$Q/$stem.log" | tail -1 | cut -c1-200)"
  g "$stem"
}
X="ASTRAL_Q4_DENSE_MMA=f16 ASTRAL_Q4_TMAX=1024 ASTRAL_Q8_WARP_ROWS=4 ASTRAL_Q4_AHEAD=16 ASTRAL_Q4_AHEAD_V=0 ASTRAL_Q4_FAST_SMALL=1 ASTRAL_Q4_AHEAD_UP=1 ASTRAL_Q4_GRAPH=2 ASTRAL_Q4_DRAFT=q8"
g before
X="$X ASTRAL_Q4_DRAFT_FLOOR=0.35"
run "T1" T1 "$F" "$X" qwen4-turns "$M" "$D" "$Q/T1" --turns 65536,69632,73728,77824,81920 --chain --score --n 256 --tmax 1024 @"$QG/doc_204800.ids"
run "T2" T2 "$F" "$X" qwen4-turns "$M" none "$Q/T2" --turns 65536,69632,73728,77824,81920 --chain --score --n 256 --tmax 1024 @"$QG/doc_204800.ids"
run "T3" T3 "$F" "$X" qwen4-turns "$M" "$D" "$Q/T3" --turns 180224,184320,188416 --chain --score --n 256 --tmax 1024 @"$QG/doc_204800.ids"
run "T4" T4 "$F" "$X" qwen4-turns "$M" "$D" "$Q/T4" --turns 98304,99328,100352,101376 --chain --score --n 256 --tmax 1024 @"$QG/doc_204800.ids"
CORPUS="$LAB/runs/t17/inputs/corpus.txt"
HK="$E $X ASTRAL_Q4_REUSE=1"
armenv() { case $1 in hr) echo "$HK" ;; *) echo "" ;; esac; }
needle() {  # arm, ctx, cases
  local a=$1 ctx=$2 S SP up cs m t d key
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 200 > "$Q/H_$a.mem" 2>/dev/null &
  S=$!
  env $(armenv "$a") "$F" serve-qwen4 "$M" --no-draft --ctx "$ctx" --tmax 1024 --port 8793 > "$Q/H_$a.serve.log" 2>&1 &
  SP=$!
  up=1; for _ in $(seq 1 150); do curl -sf localhost:8793/health > /dev/null && { up=0; break; }; kill -0 $SP 2>/dev/null || break; sleep 2; done
  if [ $up = 0 ]; then
    for cs in $3; do
      m=${cs%%:*}; t=${cs#*:}; d=${t#*:}; t=${t%%:*}
      key=$((20000 + (t / 1024) * 89 + ${d#0.} * 137 + $([ "$m" = vt ] && echo 5000 || echo 0)))
      timeout 1800 python3 -I scratch/q4_needle.py http://localhost:8793 "$CORPUS" "$t" "$d" "$key" --mode "$m" --full "$Q/H_${a}_${m}_${t}_$d.json" >> "$Q/H_$a.jsonl" 2>> "$Q/H_$a.err"
    done
    log "G3 H $a: $(python3 -I -c 'import json,sys; r=[json.loads(l) for l in open(sys.argv[1])]; print(len(r), "cases,", sum(x["found"] for x in r), "found,", sum(x["fit_ok"] for x in r), "fit")' "$Q/H_$a.jsonl" 2>&1)"
  else log "G3 H $a: server did not come up: $(tail -2 "$Q/H_$a.serve.log" | tr '\n' ' ')"; fi
  kill $SP 2>/dev/null; wait $SP 2>/dev/null; kill $S 2>/dev/null; wait $S 2>/dev/null
  log "G3 H $a peak $(sort -n "$Q/H_$a.mem" | tail -1) MiB"
  g "H_$a"
}
cases() { local m t d out=""; for t in $1; do for m in single vt; do for d in $([ $m = single ] && echo "0.1 0.25 0.5 0.75 0.9" || echo "0.5 0.9"); do out="$out $m:$t:$d"; done; done; done; echo "$out"; }
needle hr 206848 "$(cases "32768 65536 131072 204800")"
g after
python3 -IB - "$Q" > "$Q/verdict.txt" 2>&1 <<'PY'
import json, os, sys
q = sys.argv[1]
turns, res = [], {}
for t in ("T1", "T2", "T3", "T4"):
    try: j = json.load(open(os.path.join(q, t + ".json")))
    except (OSError, ValueError): print(t, "MISSING"); continue
    for r in j["turns"]:
        turns.append((t, r))
cont = [(t, r) for t, r in turns if r["path"] == "continue"]
sc = [(t, r, r.get("score")) for t, r in cont]
def pool(k, f):
    n = sum(s["positions"] for _, _, s in sc if s)
    return sum(s[k][f] * s["positions"] for _, _, s in sc if s) / n if n else float("nan")
for t, r, s in sc:
    if s: print("%s prompt %7d A |d| %.2e argmax %.4f delta %+.2e | P0 |d| %.2e argmax %.4f delta %+.2e | prefill %5.0f vs %6.0f ms" % (t, r["prompt"], s["reuse"]["mean_abs_delta"], s["reuse"]["argmax_agree"], s["reuse"]["mean_delta"], s["p0_prefix"]["mean_abs_delta"], s["p0_prefix"]["argmax_agree"], s["p0_prefix"]["mean_delta"], r["reuse"]["prefill_ms"], r["cold"]["prefill_ms"]))
ok_n = len(turns) == 17 and len(cont) == 13 and all(s for _, _, s in sc)
res["R-a"] = (ok_n and all(r["replay_bitwise"] for _, r in turns), "%d turns, %d continue, replay bitwise %d" % (len(turns), len(cont), sum(r["replay_bitwise"] for _, r in turns)))
res["R-b"] = (ok_n and all(r["first_equal"] for _, r in turns), "first token equal %d / %d" % (sum(r["first_equal"] for _, r in turns), len(turns)))
ad, pd = pool("reuse", "mean_abs_delta"), pool("p0_prefix", "mean_abs_delta")
res["R-c"] = (ok_n and ad <= pd, "pooled |delta| A %.4e vs P0 %.4e" % (ad, pd))
aa, pa = pool("reuse", "argmax_agree"), pool("p0_prefix", "argmax_agree")
res["R-d"] = (ok_n and aa >= pa - 0.005, "pooled argmax agreement A %.4f vs P0 %.4f" % (aa, pa))
md = pool("reuse", "mean_delta")
res["R-e"] = (ok_n and md <= 0.002, "pooled mean delta A %+.3e nats (P0 %+.3e)" % (md, pool("p0_prefix", "mean_delta")))
fr = [r["reuse"]["prefill_ms"] / r["cold"]["prefill_ms"] for _, r in cont]
res["R-f"] = (ok_n and max(fr) <= 0.25, "reuse / cold prefill max %.3f" % max(fr or [9]))
try:
    h = [json.loads(l) for l in open(os.path.join(q, "H_hr.jsonl"))]
    res["R-g"] = (len(h) == 28 and all(x["found"] for x in h), "%d cases, %d found" % (len(h), sum(x["found"] for x in h)))
except OSError: res["R-g"] = (False, "missing")
for k in sorted(res): print(k, "PASS" if res[k][0] else "FAIL", res[k][1])
print("R1", "PASS" if all(v[0] for v in res.values()) else "FAIL")
PY
log "verdict: $(tr '\n' '|' < "$Q/verdict.txt" | cut -c1-900)"
log "R1_DONE"
