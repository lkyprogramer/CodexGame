#!/usr/bin/env bash
# Q4-21 P2: h7r's prefill with tmax 4096 and the Q4-21 prefill options. Frozen contract (v3.0.282, written before the runs; thresholds
# of G1 - G6 as H4 - H7b):
#   binary  F = astral-q4-ba6f4a3c (fork ba6f4a3; built here, sha256 logged)
#   arm h8  h7 (h6 + ASTRAL_Q4_GRAPH=2) with ASTRAL_Q4_TMAX=4096 and ASTRAL_Q4_ATTN_MMA=1 ASTRAL_Q4_HC_MMA=1 ASTRAL_Q4_P1_ROUTER=1 ASTRAL_Q4_IDX_MMA=1 ASTRAL_GDN_R8=1 ASTRAL_Q4_GEMM_L=1 ASTRAL_Q4_MOE_NOREP=1
#           (P1: ATTN_MMA, HC_MMA, P1_ROUTER, IDX_MMA, GDN_R8 move bits; GEMM_L and MOE_NOREP keep them). All of them act only on
#           launches of more than 16 tokens, so decode and verify keep their bits. Spec runs as before (+ arena, q8 draft,
#           floor 0.35); serve needles with ASTRAL_Q4_REUSE=1 (h7r).
#   G1 - G6 as H4 - H7b (E1 / N / N200 against E_k / N_k / N200_k; 28 needles; selftest; spec equal to plain greedy for S a1 a2 a3 l
#           and L 204,800; at least 4,096 MiB free at the end of L 204,800)
#   G7  L 204,800 again at tmax 2048 (Lt): plain greedy tokens equal L's (the prefill does not depend on the launch split)
#   G8  decode speed: spec ms per token of each of S a1 a2 a3 l and L 204,800 <= 1.02 x H7b's (h7)
#   G9  cold prefill (qwen4-spec none, 2 runs, the faster counts): doc 32,768 / 131,072 / 204,800 <= 0.70 x h7's
#       (7,963 / 33,709 / 54,695 ms, Q4-21 step 2 r2)
# PASS needs G1 - G9: then h8 (+ ASTRAL_Q4_REUSE=1 in serve) is the H-S deployment configuration. G6 failing alone with Lt meeting
# G6's bound: h8 at tmax 2048 instead (G7 makes it the same bits).
# usage (from $LAB): (setsid bash scratch/q4_p2_gate.sh <package commit> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/p2_gate"; H7="$LAB/runs/q4/h7b_gate"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=ba6f4a3c95c3b72278593c435e6b3b0f7a33bfeb
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; E7="$LAB/runs/queue_20261207e"; QG="$LAB/runs/queue_20261207g"; PY="$LAB/venv/bin/python"
CORPUS="$LAB/runs/t17/inputs/corpus.txt"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
log "package $PC; F $FC"
git -C src/astral fetch -q "$LAB/scratch/q4r_nr.bundle" +q4-m0:refs/heads/q4-m0; sleep 2
bash scratch/q4_precheck.sh "$LAB/scratch/q4r_nr.bundle" "$FC" "$Q/precheck" > "$Q/precheck.out" 2>&1
log "precheck rc=$?: $(grep -E '^(fmt|clippy|diag)' "$Q/precheck/precheck.txt" 2>/dev/null | tr '\n' ' ')"
bash scratch/safe_io.sh || { log "timing phase: not building"; exit 1; }
B() { CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" \
      CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" nice -n 19 "$@"; }
( cd src/q4m0 && [ "$(git rev-parse HEAD)" = "$FC" ] && B cargo build --release -j 2 -p astral-cli > "$Q/build.log" 2>&1 \
    && cp -p "$LAB/build/q4m0-target/release/astral" "$F" ) || { log "build failed (build.log)"; exit 1; }
grep -E "/(e1\.jobs|lb|lb200)\.jsonl$" "$E7/inputs.sha256" | sha256sum -c --quiet - || { log "M2a jobs changed"; exit 1; }
log "binary $(sha256sum "$F" | cut -c1-16); IQ $(stat -c %s "$IQ") bytes"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" > /dev/null; log "page cache: read in $(( $(date +%s) - t0 )) s"
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX ASTRAL_Q4_PROFILE ASTRAL_Q4_DENSE_KEEP ASTRAL_Q4_ARENA ASTRAL_Q4_DRAFT ASTRAL_SPEC_LOG ASTRAL_SAMPLE ASTRAL_Q4_IDX_ROWS ASTRAL_Q4_SPARSE_G ASTRAL_GDN_TWOPASS ASTRAL_Q4_DENSE_MMA ASTRAL_Q4_PLE_READERS ASTRAL_Q4_EXPERTS_GGUF ASTRAL_Q4_IQ_MMA ASTRAL_Q4_AHEAD ASTRAL_Q4_AHEAD_V ASTRAL_Q4_AHEAD_MB ASTRAL_Q8_WARP_ROWS ASTRAL_Q8_WARP_ROWS_MIN_N ASTRAL_Q4_DRAFT_FLOOR ASTRAL_Q4_REUSE ASTRAL_SPEC_CHANCE ASTRAL_Q4_HC_Q8 ASTRAL_GEMV_NARROW ASTRAL_Q4_FAST_SMALL ASTRAL_Q4_AHEAD_UP ASTRAL_GEMV_ILP ASTRAL_Q4_GRAPH ASTRAL_Q4_ATTN_MMA ASTRAL_Q4_HC_MMA ASTRAL_Q4_P1_ROUTER ASTRAL_Q4_IDX_MMA ASTRAL_GDN_R8 ASTRAL_Q4_GEMM_L ASTRAL_Q4_MOE_NOREP
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
HK="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_EXPERTS_GGUF=$IQ ASTRAL_Q4_DENSE_MMA=f16 ASTRAL_Q4_TMAX=4096 ASTRAL_Q8_WARP_ROWS=4 ASTRAL_Q4_AHEAD=16 ASTRAL_Q4_AHEAD_V=0 ASTRAL_Q4_FAST_SMALL=1 ASTRAL_Q4_AHEAD_UP=1 ASTRAL_Q4_GRAPH=2 ASTRAL_Q4_ATTN_MMA=1 ASTRAL_Q4_HC_MMA=1 ASTRAL_Q4_P1_ROUTER=1 ASTRAL_Q4_IDX_MMA=1 ASTRAL_GDN_R8=1 ASTRAL_Q4_GEMM_L=1 ASTRAL_Q4_MOE_NOREP=1"
armenv() { case $1 in hf) echo "$HK" ;; hr) echo "$HK ASTRAL_Q4_REUSE=1" ;; hf2) echo "${HK/ASTRAL_Q4_TMAX=4096/ASTRAL_Q4_TMAX=2048} ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_DRAFT_FLOOR=0.35" ;; hfad) echo "$HK ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_DRAFT_FLOOR=0.35" ;; *) echo "" ;; esac; }
run() {  # tag, stem, arm, astral words...
  local tag=$1 stem=$2 a=$3 used S c; shift 3
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return; }
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  env $(armenv "$a") timeout 5400 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(grep -E '^qwen4-spec|^xm-score|cases passed|rror' "$Q/$stem.log" | tail -1 | cut -c1-200)"
  g "$stem"
}
g before
run "G4 selftest" K - selftest
( export ASTRAL_Q4_PROFILE=P0 XM_ENGINE=astral XM_MODEL=qwen4-35b-a3b/radixark-nvfp4 XM_PROFILE=qwen4/astral/P0 XM_MODEL_ID=qwen4-35b-a3b/radixark-nvfp4 \
    XM_ENGINE_COMMIT="$FC" XM_BINARY_SHA256="$(sha256sum "$F" | cut -d' ' -f1)" \
    XM_ASSET_SHA256=b3251d9a02dbf8b02fafffc9debc92ee461a46841d4d5330f7834834cdd9aedf \
    XM_TOKENIZER_SHA256=acfb8b5f1aefe5b6705cb33f4bd82e0525efcd6c26658f26a15397696983262e
  run "G1 E1" E_hf hf xm-score "$M" "$E7/e1.jobs.jsonl" "$Q/E_hf.jsonl"
  run "G2 N" N_hf hf xm-score "$M" "$E7/lb.jsonl" "$Q/N_hf.jsonl"
  run "G2 N200" N200_hf hf xm-score "$M" "$E7/lb200.jsonl" "$Q/N200_hf.jsonl" )
for p in "E_k E_hf" "N_k N_hf" "N200_k N200_hf"; do
  set -- $p; nice -n 19 "$PY" -I scratch/q4_nll_compare.py "$E7/$1.jsonl" "$Q/$2.jsonl" > "$Q/cmp_$2.json" 2> "$Q/cmp_$2.err"; log "cmp $2 rc=$?"
done
for p in a1 a2 a3 l; do run "G5 S $p" "S_$p" hfad qwen4-spec "$M" "$D" "$Q/S_$p" --n 192 --tmax 4096 @"$QG/$p.ids"; done
run "G5 G6 L 204800" L_204800 hfad qwen4-spec "$M" "$D" "$Q/L_204800" --n 256 --capacity 206848 --tmax 4096 @"$QG/doc_204800.ids"
run "G7 Lt 204800" Lt_204800 hf2 qwen4-spec "$M" "$D" "$Q/Lt_204800" --n 256 --capacity 206848 --tmax 2048 @"$QG/doc_204800.ids"
for r in 1 2; do for n in doc_32768 doc_131072 doc_204800; do
  run "G9 T $n $r" "T_${n}_$r" hf qwen4-spec "$M" none "$Q/T_${n}_$r" --n 2 --capacity 206848 --tmax 4096 @"$QG/$n.ids"
done; done
needle() {  # arm, ctx, cases
  local a=$1 ctx=$2 S SP up cs m t d key
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 200 > "$Q/H_$a.mem" 2>/dev/null &
  S=$!
  env $(armenv "$a") "$F" serve-qwen4 "$M" --no-draft --ctx "$ctx" --tmax 4096 --port 8793 > "$Q/H_$a.serve.log" 2>&1 &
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
import json, os, re, sys
q = sys.argv[1]
def load(p):
    try: return json.load(open(p))
    except (OSError, ValueError): return None
res = {}
e = load(os.path.join(q, "cmp_E_hf.json"))
if e and not e.get("errors"):
    r = e["result"]; gm = max(v["ratio"] for v in r["groups"].values())
    res["G1"] = (r["items"] == 283 and r["pooled_ci95"][1] <= 1.020 and len(r["groups"]) == 8 and gm <= 1.030,
                 "pooled %.5f upper %.5f, max group %.5f, groups %d, items %d" % (r["pooled_ratio"], r["pooled_ci95"][1], gm, len(r["groups"]), r["items"]))
else: res["G1"] = (False, "missing")
bins = []
for s in ("N_hf", "N200_hf"):
    j = load(os.path.join(q, "cmp_%s.json" % s))
    if j and not j.get("errors"): bins += [(k, v["ratio"]) for k, v in j["result"]["groups"].items()]
res["G2"] = (len(bins) == 6 and all(v <= 1.040 for _, v in bins), ", ".join("%s %.5f" % b for b in bins) or "missing")
try:
    h = [json.loads(l) for l in open(os.path.join(q, "H_hr.jsonl"))]
    res["G3"] = (len(h) == 28 and all(x["found"] for x in h), "%d cases, %d found" % (len(h), sum(x["found"] for x in h)))
except OSError: res["G3"] = (False, "missing")
k = open(os.path.join(q, "K.log")).read() if os.path.exists(os.path.join(q, "K.log")) else ""
m = re.search(r"(\d+) / (\d+) cases passed", k)
res["G4"] = (bool(m) and m.group(1) == m.group(2) and "FAIL" not in k, m.group(0) if m else "missing")
eq = []
for s in ("S_a1", "S_a2", "S_a3", "S_l", "L_204800"):
    j = load(os.path.join(q, s + ".json"))
    lp = os.path.join(q, s + ".log")
    eq.append((s, bool(j) and os.path.exists(lp) and "equal to plain greedy: true" in open(lp).read()))
res["G5"] = (all(v for _, v in eq), ", ".join("%s %s" % (s, "same" if v else "DIFFERENT") for s, v in eq))
def free_end(j): return (j["memory"]["total"] - {x["mark"]: x["used"] for x in j["memory"]["used"]}["end"]) / 2**20
j, jt = load(os.path.join(q, "L_204800.json")), load(os.path.join(q, "Lt_204800.json"))
res["G6"] = (bool(j) and free_end(j) >= 4096, "free at end %.1f MiB (tmax 2048: %s)" % (free_end(j) if j else -1, "%.1f MiB" % free_end(jt) if jt else "missing"))
res["G7"] = (bool(j and jt) and j["plain"]["tokens"] == jt["plain"]["tokens"], "L vs Lt plain tokens %s" % ("equal" if j and jt and j["plain"]["tokens"] == jt["plain"]["tokens"] else "DIFFERENT or missing"))
h7 = os.path.join(os.path.dirname(q), "h7b_gate")
sp = []
for s in ("S_a1", "S_a2", "S_a3", "S_l", "L_204800"):
    a, b = load(os.path.join(q, s + ".json")), load(os.path.join(h7, s + ".json"))
    if a and b:
        ms = lambda j: j["spec"]["decode_ms"] / (len(j["spec"]["tokens"]) - 1)
        sp.append((s, ms(a), ms(b)))
res["G8"] = (len(sp) == 5 and all(a <= 1.02 * b for _, a, b in sp), ", ".join("%s %.3f vs %.3f ms (%+.1f%%)" % (s, a, b, (a / b - 1) * 100) for s, a, b in sp) or "missing")
ref = {"doc_32768": 7963.0, "doc_131072": 33709.0, "doc_204800": 54695.0}
pf = []
for n, b in ref.items():
    v = [load(os.path.join(q, "T_%s_%d.json" % (n, r))) for r in (1, 2)]
    v = [x["plain"]["prefill_ms"] for x in v if x]
    pf.append((n, min(v) if v else None, b))
res["G9"] = (all(a is not None and a <= 0.70 * b for _, a, b in pf), ", ".join("%s %s vs %.0f ms (%s)" % (n, "%.0f" % a if a else "missing", b, "%+.1f%%" % ((a / b - 1) * 100) if a else "-") for n, a, b in pf))
for k2 in sorted(res): print(k2, "PASS" if res[k2][0] else "FAIL", res[k2][1])
print("P2", "PASS" if all(v[0] for v in res.values()) else "FAIL")
PY
log "verdict: $(tr '\n' '|' < "$Q/verdict.txt")"
log "P2_DONE"
