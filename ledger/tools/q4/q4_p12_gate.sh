#!/usr/bin/env bash
# Q4-21 P12. v3.0.329 / 331 smokes s8au, s8aw, s8az: ASTRAL_Q4_BF16_MW=1 (the HC dz GEMM in 32-row x 320-output blocks,
# astral_gemm_bf16_f16_mw, from 3,840 rows) bit for bit: 204,800 prefill -0.4% to -0.6% vs h17b. Frozen contract (P11's gates; the
# control runs on the P11 deployment binary so that everything else in the new commit is measured too):
#   binary  F = astral-q4-<fork commit> built here from the bundle after scratch/q4_precheck.sh (sha256 logged);
#           F0 = astral-q4-d7091645 (the P11 deployment binary, sha256 logged)
#   arm h18b h17b + ASTRAL_Q4_BF16_MW=1 on F (--tmax 4096). Spec + arena, q8 draft, floor 0.35; serve needles with ASTRAL_Q4_REUSE=1 (h18br).
#   control h17b (the P11 PASS configuration without REUSE) on F0.
#   G1 G2 G3 G4 G5 G6 G8 G10 as P11 on h18b; G7 keeps bits: at each G9 length and round, h18b's prefill hash and 64 plain tokens
#   equal h17b's; G9 median h18b / h17b <= 0.997 at doc 204,800 and <= 1.00 at 32,768 and 131,072
# PASS needs G1 - G10: then h18br (h18b + ASTRAL_Q4_REUSE=1) on this fork commit is the H-S deployment configuration.
# usage (from $LAB): (setsid bash scratch/q4_p12_gate.sh <package commit> <fork commit, full> <bundle, absolute> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/p12_gate"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?fork commit}; BU=${3:?bundle}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; E7="$LAB/runs/queue_20261207e"; QG="$LAB/runs/queue_20261207g"; PY="$LAB/venv/bin/python"
CORPUS="$LAB/runs/t17/inputs/corpus.txt"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
log "package $PC; F $FC"
git -C src/astral fetch -q "$BU" +q4-m0:refs/heads/q4-m0; sleep 2
bash scratch/q4_precheck.sh "$BU" "$FC" "$Q/precheck" > "$Q/precheck.out" 2>&1
log "precheck rc=$?: $(grep -E '^(fmt|clippy|diag)' "$Q/precheck/precheck.txt" 2>/dev/null | tr '\n' ' ')"
bash scratch/safe_io.sh || { log "timing phase: not building"; exit 1; }
B() { CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" \
      CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" nice -n 19 "$@"; }
( cd src/q4m0 && [ "$(git rev-parse HEAD)" = "$FC" ] && B cargo build --release -j 2 -p astral-cli > "$Q/build.log" 2>&1 \
    && cp -p "$LAB/build/q4m0-target/release/astral" "$F" ) || { log "build failed (build.log)"; exit 1; }
[ -x "$F" ] || { log "no binary $F"; exit 1; }
grep -E "/(e1\.jobs|lb|lb200)\.jsonl$" "$E7/inputs.sha256" | sha256sum -c --quiet - || { log "M2a jobs changed"; exit 1; }
F0="$LAB/runs/q4/bin/astral-q4-d7091645"; [ -x "$F0" ] || { log "no binary $F0"; exit 1; }
log "binary $(sha256sum "$F" | cut -c1-16); F0 $(sha256sum "$F0" | cut -c1-16); IQ $(stat -c %s "$IQ") bytes"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" "$D"/*.safetensors > /dev/null; log "page cache: read in $(( $(date +%s) - t0 )) s"
export CUDA_MODULE_LOADING=EAGER
for v in $(compgen -v ASTRAL_); do unset "$v"; done
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
HK="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_EXPERTS_GGUF=$IQ ASTRAL_Q4_DENSE_MMA=f16 ASTRAL_Q8_WARP_ROWS=4 ASTRAL_Q4_AHEAD=16 ASTRAL_Q4_AHEAD_V=0 ASTRAL_Q4_FAST_SMALL=1 ASTRAL_Q4_AHEAD_UP=1 ASTRAL_Q4_GRAPH=2"
H8="$HK ASTRAL_Q4_TMAX=2048 ASTRAL_Q4_ATTN_MMA=1 ASTRAL_Q4_HC_MMA=1 ASTRAL_Q4_P1_ROUTER=1 ASTRAL_Q4_IDX_MMA=1 ASTRAL_GDN_R8=1 ASTRAL_Q4_GEMM_L=1 ASTRAL_Q4_MOE_NOREP=1 ASTRAL_Q4_HC_FUSE=1"
H9="$H8 ASTRAL_Q4_BF16_L=1 ASTRAL_Q4_HC_IRMS=1 ASTRAL_Q4_PF_OVERLAP=1"
H10="$H9 ASTRAL_Q4_DENSE_S8=1 ASTRAL_Q4_IQ_S8=1 ASTRAL_Q4_TOPK2=1 ASTRAL_Q4_IQ_T128=1"
H11="$H10 ASTRAL_Q4_BF16_M=1 ASTRAL_Q4_ATTN_NS=4 ASTRAL_Q4_SWQ8=1"
H12="$H11 ASTRAL_Q4_SCRATCH_ALIAS=1 ASTRAL_Q4_TMAX=4096"
H13="$H12 ASTRAL_Q4_IQ_RAW=1 ASTRAL_Q4_S8_SC=1 ASTRAL_GDN_R8V=1 ASTRAL_Q4_ATTN_KV1=1 ASTRAL_Q4_HC_MIX2=1 ASTRAL_Q4_HC_LAZY=1 ASTRAL_Q4_IQ_W8=1 ASTRAL_Q4_PREQ=1 ASTRAL_Q4_IQ_SWQ=1"
H14="$H13 ASTRAL_Q4_COMB_INJ=1 ASTRAL_Q4_QX_SHARE=1 ASTRAL_Q4_MIX_Q=1 ASTRAL_Q4_S8_LW=1 ASTRAL_Q4_IDX_G=1 ASTRAL_Q4_TOPK3=1"
H15="$H14 ASTRAL_Q4_IQ_LB=1"
H16="$H15 ASTRAL_Q4_ATTN_VT=3"
H17="$H16 ASTRAL_GDN_R8U=4"; NEW="ASTRAL_Q4_BF16_MW=1"
SD="ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_DRAFT_FLOOR=0.35"
armenv() { case $1 in h18) echo "$H17 $NEW" ;; h18r) echo "$H17 $NEW ASTRAL_Q4_REUSE=1" ;; h18ad) echo "$H17 $NEW $SD" ;; h17ad) echo "$H17 $SD" ;; h17) echo "$H17" ;; *) echo "" ;; esac; }
binof() { case $1 in h17|h17ad) echo "$F0" ;; *) echo "$F" ;; esac; }
tm() { echo 4096; }
run() {  # tag, stem, arm, astral words...
  local tag=$1 stem=$2 a=$3 used S c; shift 3
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return; }
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  env $(armenv "$a") ASTRAL_SPEC_HASH=1 timeout 5400 "$(binof "$a")" "$@" > "$Q/$stem.log" 2>&1; c=$?
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(grep -E '^qwen4-spec|^xm-score|cases passed|replay bitwise|rror' "$Q/$stem.log" | tail -1 | cut -c1-200)"
  g "$stem"
}
g before
run "G4 selftest" K - selftest
( export ASTRAL_Q4_PROFILE=P0 XM_ENGINE=astral XM_MODEL=qwen4-35b-a3b/radixark-nvfp4 XM_PROFILE=qwen4/astral/P0 XM_MODEL_ID=qwen4-35b-a3b/radixark-nvfp4 \
    XM_ENGINE_COMMIT="$FC" XM_BINARY_SHA256="$(sha256sum "$F" | cut -d' ' -f1)" \
    XM_ASSET_SHA256=b3251d9a02dbf8b02fafffc9debc92ee461a46841d4d5330f7834834cdd9aedf \
    XM_TOKENIZER_SHA256=acfb8b5f1aefe5b6705cb33f4bd82e0525efcd6c26658f26a15397696983262e
  run "G1 E1" E_h18 h18 xm-score "$M" "$E7/e1.jobs.jsonl" "$Q/E_h18.jsonl"
  run "G2 N" N_h18 h18 xm-score "$M" "$E7/lb.jsonl" "$Q/N_h18.jsonl"
  run "G2 N200" N200_h18 h18 xm-score "$M" "$E7/lb200.jsonl" "$Q/N200_h18.jsonl" )
for p in "E_k E_h18" "N_k N_h18" "N200_k N200_h18"; do
  set -- $p; nice -n 19 "$PY" -I scratch/q4_nll_compare.py "$E7/$1.jsonl" "$Q/$2.jsonl" > "$Q/cmp_$2.json" 2> "$Q/cmp_$2.err"; log "cmp $2 rc=$?"
done
for a in h18ad h17ad; do run "warm-up $a" "W_$a" $a qwen4-spec "$M" "$D" "$Q/W_$a" --n 192 --tmax 4096 @"$QG/a1.ids"; done
grep -q "equal to plain greedy: true" "$Q/W_h18ad.log" || { log "h18b warm-up spec run not equal to plain greedy: stop (P12 FAIL)"; g after; exit 1; }
for r in 1 2; do
  if [ $r = 1 ]; then o="h18ad h17ad"; else o="h17ad h18ad"; fi
  for p in a1 a2 a3 l; do for a in $o; do
    run "G5 G8 S $p $a $r" "S_${p}_${a}_$r" $a qwen4-spec "$M" "$D" "$Q/S_${p}_${a}_$r" --n 192 --tmax 4096 @"$QG/$p.ids"
  done; done
  for a in $o; do
    run "G5 G6 G8 L 204800 $a $r" "L_${a}_$r" $a qwen4-spec "$M" "$D" "$Q/L_${a}_$r" --n 256 --capacity 206848 --tmax 4096 @"$QG/doc_204800.ids"
  done
done
for r in 1 2 3; do for n in doc_32768 doc_131072 doc_204800; do
  if [ $((r % 2)) = 1 ]; then o="h18 h17"; else o="h17 h18"; fi
  for a in $o; do run "G9 T $n $a $r" "T_${n}_${a}_$r" $a qwen4-spec "$M" none "$Q/T_${n}_${a}_$r" --n 64 --capacity 206848 --tmax $(tm $a) @"$QG/$n.ids"; done
done; done
run "G10 turns m1" R_m1 h18 qwen4-turns "$M" none "$Q/R_m1" --turns 4097,4105,8001 --capacity 8192 --tmax 128 --n 200 @"$QG/doc_32768.ids"
run "G10 turns m3" R_m3 h18 qwen4-turns "$M" none "$Q/R_m3" --turns 4099,4107,8003 --capacity 8192 --tmax 128 --n 200 @"$QG/doc_32768.ids"
needle() {  # arm, ctx, cases
  local a=$1 ctx=$2 S SP up cs m t d key
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 200 > "$Q/H_$a.mem" 2>/dev/null &
  S=$!
  env $(armenv "$a") "$F" serve-qwen4 "$M" --no-draft --ctx "$ctx" --tmax $(tm $a) --port 8793 > "$Q/H_$a.serve.log" 2>&1 &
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
needle h18r 206848 "$(cases "32768 65536 131072 204800")"
g after
python3 -IB - "$Q" > "$Q/verdict.txt" 2>&1 <<'PY'
import json, os, re, statistics, sys
q = sys.argv[1]
def load(p):
    try: return json.load(open(p))
    except (OSError, ValueError): return None
def lj(n): return load(os.path.join(q, n + ".json"))
res = {}
e = load(os.path.join(q, "cmp_E_h18.json"))
if e and not e.get("errors"):
    r = e["result"]; gm = max(v["ratio"] for v in r["groups"].values())
    res["G1"] = (r["items"] == 283 and r["pooled_ci95"][1] <= 1.020 and len(r["groups"]) == 8 and gm <= 1.030,
                 "pooled %.5f upper %.5f, max group %.5f, groups %d, items %d" % (r["pooled_ratio"], r["pooled_ci95"][1], gm, len(r["groups"]), r["items"]))
else: res["G1"] = (False, "missing")
bins = []
for s in ("N_h18", "N200_h18"):
    j = load(os.path.join(q, "cmp_%s.json" % s))
    if j and not j.get("errors"): bins += [(k, v["ratio"]) for k, v in j["result"]["groups"].items()]
res["G2"] = (len(bins) == 6 and all(v <= 1.040 for _, v in bins), ", ".join("%s %.5f" % b for b in bins) or "missing")
try:
    h = [json.loads(l) for l in open(os.path.join(q, "H_h18r.jsonl"))]
    res["G3"] = (len(h) == 28 and all(x["found"] for x in h), "%d cases, %d found" % (len(h), sum(x["found"] for x in h)))
except OSError: res["G3"] = (False, "missing")
k = open(os.path.join(q, "K.log")).read() if os.path.exists(os.path.join(q, "K.log")) else ""
m = re.search(r"(\d+) / (\d+) cases passed", k)
res["G4"] = (bool(m) and m.group(1) == m.group(2) and "FAIL" not in k, m.group(0) if m else "missing")
runs = [("S_%s_%%s_%d" % (p, r)) for r in (1, 2) for p in ("a1", "a2", "a3", "l")] + [("L_%%s_%d" % r) for r in (1, 2)]
eq = [os.path.exists(os.path.join(q, n % "h18ad" + ".log")) and "equal to plain greedy: true" in open(os.path.join(q, n % "h18ad" + ".log")).read() for n in runs]
res["G5"] = (all(eq) and len(eq) == 10, "%d of %d h18b spec runs equal to plain greedy" % (sum(eq), len(eq)))
g6, ok6 = [], True
for r in (1, 2):
    j = lj("L_h18ad_%d" % r)
    try:
        fe = (j["memory"]["total"] - {x["mark"]: x["used"] for x in j["memory"]["used"]}["end"]) / 2**20
        fm = 24564 - max(int(x) for x in open(os.path.join(q, "L_h18ad_%d.mem" % r)) if x.strip().isdigit())
    except (TypeError, OSError, ValueError, KeyError): fe, fm = -1.0, -1
    ok6 = ok6 and fe >= 4096 and fm >= 4096
    g6.append("round %d free at end %.1f MiB, whole-run minimum %d MiB" % (r, fe, fm))
res["G6"] = (ok6, ", ".join(g6))
g7 = []
for r in (1, 2, 3):
    for n in ("doc_32768", "doc_131072", "doc_204800"):
        a, b = lj("T_%s_h18_%d" % (n, r)), lj("T_%s_h17_%d" % (n, r))
        g7.append(bool(a and b) and a["plain"]["prefill_hash"] == b["plain"]["prefill_hash"] and a["plain"]["tokens"] == b["plain"]["tokens"])
res["G7"] = (len(g7) == 9 and all(g7), "h18b vs h17b prefill hash and 64 tokens: %d of 9 pairs equal" % sum(g7))
tot = {a: [0.0, 0] for a in ("h18ad", "h17ad")}; e2 = {a: 0.0 for a in tot}; per = []; n8 = 0
for n in runs:
    x, c = lj(n % "h18ad"), lj(n % "h17ad")
    if not (x and c): continue
    n8 += 1
    for a, v in (("h18ad", x), ("h17ad", c)):
        tot[a][0] += v["spec"]["decode_ms"]; tot[a][1] += len(v["spec"]["rounds"])
        if n.startswith("L_"): e2[a] += v["spec"]["prefill_ms"] + v["spec"]["decode_ms"]
    per.append("%s %.3f / %.3f" % (n % "", x["spec"]["decode_ms"] / len(x["spec"]["rounds"]), c["spec"]["decode_ms"] / len(c["spec"]["rounds"])))
mr = {a: (v[0] / v[1] if v[1] else 0.0) for a, v in tot.items()}
ok8a = n8 == 10 and mr["h18ad"] <= 1.02 * mr["h17ad"]
pd, ok8b = [], True
for n in ("doc_32768", "doc_131072", "doc_204800"):
    v = {a: [x["plain"]["decode_ms"] / x["plain"]["steps"] for x in (lj("T_%s_%s_%d" % (n, a, r)) for r in (1, 2, 3)) if x] for a in ("h18", "h17")}
    if len(v["h18"]) != 3 or len(v["h17"]) != 3:
        ok8b = False; pd.append("%s missing" % n); continue
    a8, b8 = statistics.median(v["h18"]), statistics.median(v["h17"])
    ok8b = ok8b and a8 <= 1.02 * b8
    pd.append("%s %.3f vs %.3f" % (n, a8, b8))
ok8c = n8 == 10 and e2["h18ad"] <= e2["h17ad"]
res["G8"] = (ok8a and ok8b and ok8c, "(a) ms per round %.3f vs %.3f (%+.1f%%); (b) plain ms per step %s; (c) L 204,800 prefill + decode, both rounds %.0f vs %.0f ms; per run h18b / h17b ms per round: %s" % (
    mr["h18ad"], mr["h17ad"], (mr["h18ad"] / mr["h17ad"] - 1) * 100 if mr["h17ad"] else 0, ", ".join(pd), e2["h18ad"], e2["h17ad"], ", ".join(per)))
pf, ok9 = [], True
for n in ("doc_32768", "doc_131072", "doc_204800"):
    v = {a: [x["plain"]["prefill_ms"] for x in (lj("T_%s_%s_%d" % (n, a, r)) for r in (1, 2, 3)) if x] for a in ("h18", "h17")}
    if len(v["h18"]) != 3 or len(v["h17"]) != 3:
        ok9 = False; pf.append("%s missing" % n); continue
    m9, m8 = statistics.median(v["h18"]), statistics.median(v["h17"])
    lim = 0.997 if n == "doc_204800" else 1.00
    ok9 = ok9 and m9 <= lim * m8
    pf.append("%s %.0f vs %.0f ms (%+.1f%%, limit %.3f; h18 %s, h17 %s)" % (n, m9, m8, (m9 / m8 - 1) * 100, lim, "/".join("%.0f" % x for x in v["h18"]), "/".join("%.0f" % x for x in v["h17"])))
res["G9"] = (ok9, ", ".join(pf))
rt = []
for s in ("R_m1", "R_m3"):
    j = lj(s)
    rt.append((s, bool(j) and len(j["turns"]) == 3 and all(t["replay_bitwise"] for t in j["turns"]) and [t["path"] for t in j["turns"]] == ["cold", "rewind", "rewind"]))
res["G10"] = (all(v for _, v in rt), ", ".join("%s %s" % (s, "bitwise" if v else "DIFFERENT or missing") for s, v in rt))
for k2 in sorted(res, key=lambda s: int(s[1:])): print(k2, "PASS" if res[k2][0] else "FAIL", res[k2][1])
print("P12", "PASS" if all(v[0] for v in res.values()) and len(res) == 10 else "FAIL")
PY
log "verdict: $(tr '\n' '|' < "$Q/verdict.txt")"
log "P12_DONE"
