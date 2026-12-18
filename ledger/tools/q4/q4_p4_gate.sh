#!/usr/bin/env bash
# Q4-21 P4. Exploration v3.0.288 / v3.0.289 on h9b: int8 prefill GEMMs. DENSE_S8 (dense q8_0 on int8 mma, bits of P0's int8 GEMM),
# IQ_S8 (IQ3_S / IQ3_XXS / IQ2_XXS experts on int8 mma; activations quantised to q8_0 per 32), TOPK2 (same kept blocks) and
# IQ_T128 (128-slot work items, same bits as IQ_S8). Frozen contract (v3.0.289, written before the runs):
#   binary  F = astral-q4-52da05ba (fork 52da05b, built and prechecked in runs/q4/s8e_smoke; sha256 logged; 4ba0651 is rustfmt only)
#   arm h10b h9b + ASTRAL_Q4_DENSE_S8=1 ASTRAL_Q4_IQ_S8=1 ASTRAL_Q4_TOPK2=1 ASTRAL_Q4_IQ_T128=1 (tmax 2048). Spec + arena, q8 draft,
#           floor 0.35; serve needles with ASTRAL_Q4_REUSE=1 (h10br).
#   control h9b (the P3 PASS configuration) on the same binary, interleaved with h10b.
#   G1 - G5 as P3 (E1 283 items / 8 groups: pooled upper <= 1.020, max group <= 1.030; N / N200 six bins <= 1.040; 28 needles;
#           selftest; spec equal to plain greedy for S a1 a2 a3 l and L 204,800)
#   G6  L 204,800 spec: free at end >= 4,096 MiB and whole-run minimum free (24,564 MiB - nvidia-smi peak at 100 ms) >= 4,096 MiB
#   G7  TOPK2 + IQ_T128 keep bits: doc 204,800 prefill hash and 64 plain tokens of h10b equal h9b + DENSE_S8 + IQ_S8's
#   G8  decode: over S a1 a2 a3 l and L 204,800 together, h10b spec decode ms / generated tokens <= 1.02 x the control's
#   G9  cold prefill (qwen4-spec none, --n 64), 3 interleaved pairs per length (order alternates): median h10b / median h9b
#       <= 0.93 at doc 204,800 and <= 0.95 at doc 32,768 and 131,072
#   G10 Q4-18: qwen4-turns (h10b, no draft, n 200, tmax 128) turns 4097,4105,8001 and 4099,4107,8003: replay bitwise on every turn
# PASS needs G1 - G10: then h10br (h10b + ASTRAL_Q4_REUSE=1) on fork 52da05b is the H-S deployment configuration.
# usage (from $LAB): (setsid bash scratch/q4_p4_gate.sh <package commit> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/p4_gate"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=52da05ba7aa7b8f3a651217a9b3fe6f8143efed3
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; E7="$LAB/runs/queue_20261207e"; QG="$LAB/runs/queue_20261207g"; PY="$LAB/venv/bin/python"
CORPUS="$LAB/runs/t17/inputs/corpus.txt"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
log "package $PC; F $FC"
[ -x "$F" ] || { log "no binary $F"; exit 1; }
grep -E "/(e1\.jobs|lb|lb200)\.jsonl$" "$E7/inputs.sha256" | sha256sum -c --quiet - || { log "M2a jobs changed"; exit 1; }
log "binary $(sha256sum "$F" | cut -c1-16); IQ $(stat -c %s "$IQ") bytes"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" > /dev/null; log "page cache: read in $(( $(date +%s) - t0 )) s"
export CUDA_MODULE_LOADING=EAGER
for v in $(compgen -v ASTRAL_); do unset "$v"; done
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
HK="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_EXPERTS_GGUF=$IQ ASTRAL_Q4_DENSE_MMA=f16 ASTRAL_Q8_WARP_ROWS=4 ASTRAL_Q4_AHEAD=16 ASTRAL_Q4_AHEAD_V=0 ASTRAL_Q4_FAST_SMALL=1 ASTRAL_Q4_AHEAD_UP=1 ASTRAL_Q4_GRAPH=2"
H8="$HK ASTRAL_Q4_TMAX=2048 ASTRAL_Q4_ATTN_MMA=1 ASTRAL_Q4_HC_MMA=1 ASTRAL_Q4_P1_ROUTER=1 ASTRAL_Q4_IDX_MMA=1 ASTRAL_GDN_R8=1 ASTRAL_Q4_GEMM_L=1 ASTRAL_Q4_MOE_NOREP=1 ASTRAL_Q4_HC_FUSE=1"
H9="$H8 ASTRAL_Q4_BF16_L=1 ASTRAL_Q4_HC_IRMS=1 ASTRAL_Q4_PF_OVERLAP=1"
NEW="ASTRAL_Q4_DENSE_S8=1 ASTRAL_Q4_IQ_S8=1 ASTRAL_Q4_TOPK2=1 ASTRAL_Q4_IQ_T128=1"
SD="ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_DRAFT_FLOOR=0.35"
armenv() { case $1 in h10) echo "$H9 $NEW" ;; h10r) echo "$H9 $NEW ASTRAL_Q4_REUSE=1" ;; h10ad) echo "$H9 $NEW $SD" ;; h9ad) echo "$H9 $SD" ;; h9) echo "$H9" ;; g7) echo "$H9 ASTRAL_Q4_DENSE_S8=1 ASTRAL_Q4_IQ_S8=1" ;; *) echo "" ;; esac; }
run() {  # tag, stem, arm, astral words...
  local tag=$1 stem=$2 a=$3 used S c; shift 3
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return; }
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  env $(armenv "$a") ASTRAL_SPEC_HASH=1 timeout 5400 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$?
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
  run "G1 E1" E_h10 h10 xm-score "$M" "$E7/e1.jobs.jsonl" "$Q/E_h10.jsonl"
  run "G2 N" N_h10 h10 xm-score "$M" "$E7/lb.jsonl" "$Q/N_h10.jsonl"
  run "G2 N200" N200_h10 h10 xm-score "$M" "$E7/lb200.jsonl" "$Q/N200_h10.jsonl" )
for p in "E_k E_h10" "N_k N_h10" "N200_k N200_h10"; do
  set -- $p; nice -n 19 "$PY" -I scratch/q4_nll_compare.py "$E7/$1.jsonl" "$Q/$2.jsonl" > "$Q/cmp_$2.json" 2> "$Q/cmp_$2.err"; log "cmp $2 rc=$?"
done
for p in a1 a2 a3 l; do
  run "G5 S $p" "S_$p" h10ad qwen4-spec "$M" "$D" "$Q/S_$p" --n 192 --tmax 2048 @"$QG/$p.ids"
  run "G8 control S $p" "C_S_$p" h9ad qwen4-spec "$M" "$D" "$Q/C_S_$p" --n 192 --tmax 2048 @"$QG/$p.ids"
done
run "G5 G6 L 204800" L_204800 h10ad qwen4-spec "$M" "$D" "$Q/L_204800" --n 256 --capacity 206848 --tmax 2048 @"$QG/doc_204800.ids"
run "G8 control L 204800" C_L_204800 h9ad qwen4-spec "$M" "$D" "$Q/C_L_204800" --n 256 --capacity 206848 --tmax 2048 @"$QG/doc_204800.ids"
run "G7 doc 204800 h9b+DENSE_S8+IQ_S8" G7_204800 g7 qwen4-spec "$M" none "$Q/G7_204800" --n 64 --capacity 206848 --tmax 2048 @"$QG/doc_204800.ids"
for r in 1 2 3; do for n in doc_32768 doc_131072 doc_204800; do
  if [ $((r % 2)) = 1 ]; then o="h10 h9"; else o="h9 h10"; fi
  for a in $o; do run "G9 T $n $a $r" "T_${n}_${a}_$r" $a qwen4-spec "$M" none "$Q/T_${n}_${a}_$r" --n 64 --capacity 206848 --tmax 2048 @"$QG/$n.ids"; done
done; done
run "G10 turns m1" R_m1 h10 qwen4-turns "$M" none "$Q/R_m1" --turns 4097,4105,8001 --capacity 8192 --tmax 128 --n 200 @"$QG/doc_32768.ids"
run "G10 turns m3" R_m3 h10 qwen4-turns "$M" none "$Q/R_m3" --turns 4099,4107,8003 --capacity 8192 --tmax 128 --n 200 @"$QG/doc_32768.ids"
needle() {  # arm, ctx, cases
  local a=$1 ctx=$2 S SP up cs m t d key
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 200 > "$Q/H_$a.mem" 2>/dev/null &
  S=$!
  env $(armenv "$a") "$F" serve-qwen4 "$M" --no-draft --ctx "$ctx" --tmax 2048 --port 8793 > "$Q/H_$a.serve.log" 2>&1 &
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
needle h10r 206848 "$(cases "32768 65536 131072 204800")"
g after
python3 -IB - "$Q" > "$Q/verdict.txt" 2>&1 <<'PY'
import json, os, re, statistics, sys
q = sys.argv[1]
def load(p):
    try: return json.load(open(p))
    except (OSError, ValueError): return None
res = {}
e = load(os.path.join(q, "cmp_E_h10.json"))
if e and not e.get("errors"):
    r = e["result"]; gm = max(v["ratio"] for v in r["groups"].values())
    res["G1"] = (r["items"] == 283 and r["pooled_ci95"][1] <= 1.020 and len(r["groups"]) == 8 and gm <= 1.030,
                 "pooled %.5f upper %.5f, max group %.5f, groups %d, items %d" % (r["pooled_ratio"], r["pooled_ci95"][1], gm, len(r["groups"]), r["items"]))
else: res["G1"] = (False, "missing")
bins = []
for s in ("N_h10", "N200_h10"):
    j = load(os.path.join(q, "cmp_%s.json" % s))
    if j and not j.get("errors"): bins += [(k, v["ratio"]) for k, v in j["result"]["groups"].items()]
res["G2"] = (len(bins) == 6 and all(v <= 1.040 for _, v in bins), ", ".join("%s %.5f" % b for b in bins) or "missing")
try:
    h = [json.loads(l) for l in open(os.path.join(q, "H_h10r.jsonl"))]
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
j = load(os.path.join(q, "L_204800.json"))
try: peak = max(int(x) for x in open(os.path.join(q, "L_204800.mem")) if x.strip().isdigit())
except (OSError, ValueError): peak = None
fe = free_end(j) if j else -1.0
fm = 24564 - peak if peak else -1
res["G6"] = (fe >= 4096 and fm >= 4096, "free at end %.1f MiB, whole-run minimum %d MiB" % (fe, fm))
a, b = load(os.path.join(q, "G7_204800.json")), load(os.path.join(q, "T_doc_204800_h10_1.json"))
ok7 = bool(a and b) and a["plain"]["prefill_hash"] == b["plain"]["prefill_hash"] and a["plain"]["tokens"] == b["plain"]["tokens"]
res["G7"] = (ok7, "prefill hash and 64 tokens vs h9b + DENSE_S8 + IQ_S8 %s" % ("equal" if ok7 else "DIFFERENT or missing"))
tot = {"h10b": [0.0, 0, 0], "control": [0.0, 0, 0]}
per = []
for s in ("S_a1", "S_a2", "S_a3", "S_l", "L_204800"):
    x, c = load(os.path.join(q, s + ".json")), load(os.path.join(q, "C_" + s + ".json"))
    for k3, v in (("h10b", x), ("control", c)):
        if v:
            tot[k3][0] += v["spec"]["decode_ms"]; tot[k3][1] += len(v["spec"]["tokens"]) - 1; tot[k3][2] += len(v["spec"]["rounds"])
    if x and c:
        per.append("%s %d / %d rounds" % (s, len(x["spec"]["rounds"]), len(c["spec"]["rounds"])))
ok8 = len(per) == 5
mt = {k3: (v[0] / v[1] if v[1] else 0.0, v[0] / v[2] if v[2] else 0.0) for k3, v in tot.items()}
res["G8"] = (ok8 and mt["h10b"][0] <= 1.02 * mt["control"][0], "ms per token %.3f vs control %.3f (%+.1f%%); ms per round %.3f vs %.3f (%+.1f%%); %s" % (mt["h10b"][0], mt["control"][0], (mt["h10b"][0] / mt["control"][0] - 1) * 100 if ok8 else 0, mt["h10b"][1], mt["control"][1], (mt["h10b"][1] / mt["control"][1] - 1) * 100 if ok8 else 0, ", ".join(per)))
lim = {"doc_32768": 0.95, "doc_131072": 0.95, "doc_204800": 0.93}
pf, ok9 = [], True
for n, l in lim.items():
    v = {a: [x["plain"]["prefill_ms"] for x in (load(os.path.join(q, "T_%s_%s_%d.json" % (n, a, r))) for r in (1, 2, 3)) if x] for a in ("h10", "h9")}
    if len(v["h10"]) != 3 or len(v["h9"]) != 3:
        ok9 = False; pf.append("%s missing" % n); continue
    m9, m8 = statistics.median(v["h10"]), statistics.median(v["h9"])
    ok9 = ok9 and m9 <= l * m8
    pf.append("%s %.0f vs %.0f ms (%+.1f%%, limit %.2f; h10 %s, h9 %s)" % (n, m9, m8, (m9 / m8 - 1) * 100, l, "/".join("%.0f" % x for x in v["h10"]), "/".join("%.0f" % x for x in v["h9"])))
res["G9"] = (ok9, ", ".join(pf))
rt = []
for s in ("R_m1", "R_m3"):
    j = load(os.path.join(q, s + ".json"))
    rt.append((s, bool(j) and len(j["turns"]) == 3 and all(t["replay_bitwise"] for t in j["turns"]) and [t["path"] for t in j["turns"]] == ["cold", "rewind", "rewind"]))
res["G10"] = (all(v for _, v in rt), ", ".join("%s %s" % (s, "bitwise" if v else "DIFFERENT or missing") for s, v in rt))
for k2 in sorted(res, key=lambda s: int(s[1:])): print(k2, "PASS" if res[k2][0] else "FAIL", res[k2][1])
print("P4", "PASS" if all(v[0] for v in res.values()) else "FAIL")
PY
log "verdict: $(tr '\n' '|' < "$Q/verdict.txt")"
log "P4_DONE"
