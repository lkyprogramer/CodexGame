#!/usr/bin/env bash
# Q4-21 P6b. P6 (v3.0.297) failed only G8 (a): spec ms per round +3.6% with equal rounds. Diagnosis (s8o / s8p / s8q, same binary):
# the first spec runs of a script are slow whichever arm runs them (4 ABBA rounds: +3.7% when h12b led round 1, -1.4% when it led
# round 3, -0.2 / -0.3% in rounds 2 and 4); every P6 G8 pair ran h12b first right after the scoring runs. Contract change, recorded
# in v3.0.297 before this run:
#   binary, arms and control as P6 (astral-q4-87624438; h12b = h11b + ASTRAL_Q4_SCRATCH_ALIAS=1 ASTRAL_Q4_TMAX=4096; control h11b)
#   the draft checkpoint joins the page-cache read; one discarded warm-up spec run per arm (S a1) before the measured runs
#   G5 G6 G8 measured again: S a1 a2 a3 l and L 204,800 in two rounds, h12b first in round 1, h11b first in round 2
#     G5 every h12b spec run equal to plain greedy; G6 h12b's L 204,800 (both rounds) free at end and minimum >= 4,096 MiB
#     G8 (a) spec ms per round over both rounds <= 1.02 x the control's; (b) P6's plain ms per step (unchanged runs);
#        (c) L 204,800 prefill + decode summed over both rounds <= the control's
#   G1 - G4, G7, G9, G10 carried from P6 (bitwise or timing results of the same binary and arms; G4 selftest rerun here)
# PASS needs G1 - G10: then h12br (h12b + ASTRAL_Q4_REUSE=1) on fork 8762443 is the H-S deployment configuration.
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/p6b_gate"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=87624438debd84f21e2fe70476f82589b6cd15f5
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; E7="$LAB/runs/queue_20261207e"; QG="$LAB/runs/queue_20261207g"; PY="$LAB/venv/bin/python"
CORPUS="$LAB/runs/t17/inputs/corpus.txt"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
log "package $PC; F $FC"
[ -x "$F" ] || { log "no binary $F"; exit 1; }
grep -E "/(e1\.jobs|lb|lb200)\.jsonl$" "$E7/inputs.sha256" | sha256sum -c --quiet - || { log "M2a jobs changed"; exit 1; }
log "binary $(sha256sum "$F" | cut -c1-16); IQ $(stat -c %s "$IQ") bytes"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" "$D"/*.safetensors > /dev/null; log "page cache: read in $(( $(date +%s) - t0 )) s"
export CUDA_MODULE_LOADING=EAGER
for v in $(compgen -v ASTRAL_); do unset "$v"; done
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
HK="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_EXPERTS_GGUF=$IQ ASTRAL_Q4_DENSE_MMA=f16 ASTRAL_Q8_WARP_ROWS=4 ASTRAL_Q4_AHEAD=16 ASTRAL_Q4_AHEAD_V=0 ASTRAL_Q4_FAST_SMALL=1 ASTRAL_Q4_AHEAD_UP=1 ASTRAL_Q4_GRAPH=2"
H8="$HK ASTRAL_Q4_TMAX=2048 ASTRAL_Q4_ATTN_MMA=1 ASTRAL_Q4_HC_MMA=1 ASTRAL_Q4_P1_ROUTER=1 ASTRAL_Q4_IDX_MMA=1 ASTRAL_GDN_R8=1 ASTRAL_Q4_GEMM_L=1 ASTRAL_Q4_MOE_NOREP=1 ASTRAL_Q4_HC_FUSE=1"
H9="$H8 ASTRAL_Q4_BF16_L=1 ASTRAL_Q4_HC_IRMS=1 ASTRAL_Q4_PF_OVERLAP=1"
H10="$H9 ASTRAL_Q4_DENSE_S8=1 ASTRAL_Q4_IQ_S8=1 ASTRAL_Q4_TOPK2=1 ASTRAL_Q4_IQ_T128=1"
H11="$H10 ASTRAL_Q4_BF16_M=1 ASTRAL_Q4_ATTN_NS=4 ASTRAL_Q4_SWQ8=1"
NEW="ASTRAL_Q4_SCRATCH_ALIAS=1 ASTRAL_Q4_TMAX=4096"
SD="ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_DRAFT_FLOOR=0.35"
armenv() { case $1 in h11ad) echo "$H11 $SD" ;; h12ad) echo "$H11 $SD ASTRAL_Q4_SCRATCH_ALIAS=1 ASTRAL_Q4_TMAX=4096" ;; *) echo "" ;; esac; }
tm() { case $1 in h12*) echo 4096 ;; *) echo 2048 ;; esac; }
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
for a in h12ad h11ad; do run "warm-up $a" "W_$a" $a qwen4-spec "$M" "$D" "$Q/W_$a" --n 192 --tmax $(tm $a) @"$QG/a1.ids"; done
for r in 1 2; do
  if [ $r = 1 ]; then o="h12ad h11ad"; else o="h11ad h12ad"; fi
  for p in a1 a2 a3 l; do for a in $o; do
    run "G5 G8 S $p $a $r" "S_${p}_${a}_$r" $a qwen4-spec "$M" "$D" "$Q/S_${p}_${a}_$r" --n 192 --tmax $(tm $a) @"$QG/$p.ids"
  done; done
  for a in $o; do
    run "G5 G6 G8 L 204800 $a $r" "L_${a}_$r" $a qwen4-spec "$M" "$D" "$Q/L_${a}_$r" --n 256 --capacity 206848 --tmax $(tm $a) @"$QG/doc_204800.ids"
  done
done
g after
python3 -IB - "$Q" "$LAB/runs/q4/p6_gate/verdict.txt" > "$Q/verdict.txt" 2>&1 <<'PY'
import json, os, re, sys
q, p6 = sys.argv[1], sys.argv[2]
def load(n):
    try: return json.load(open(os.path.join(q, n + ".json")))
    except (OSError, ValueError): return None
res = {}
prev = {l.split()[0]: l.rstrip("\n") for l in open(p6) if re.match(r"G\d+ ", l)} if os.path.exists(p6) else {}
for k in ("G1", "G2", "G3", "G7", "G9", "G10"):
    l = prev.get(k, "")
    res[k] = (l.split()[1:2] == ["PASS"], "carried from P6: " + (" ".join(l.split()[2:]) if l else "missing"))
k = open(os.path.join(q, "K.log")).read() if os.path.exists(os.path.join(q, "K.log")) else ""
m = re.search(r"(\d+) / (\d+) cases passed", k)
res["G4"] = (bool(m) and m.group(1) == m.group(2) and "FAIL" not in k, m.group(0) if m else "missing")
runs = [("S_%s_%%s_%d" % (p, r)) for r in (1, 2) for p in ("a1", "a2", "a3", "l")] + [("L_%%s_%d" % r) for r in (1, 2)]
eq = [(n % "h12ad", os.path.exists(os.path.join(q, n % "h12ad" + ".log")) and "equal to plain greedy: true" in open(os.path.join(q, n % "h12ad" + ".log")).read()) for n in runs]
res["G5"] = (all(v for _, v in eq) and len(eq) == 10, "%d of %d h12b spec runs equal to plain greedy" % (sum(v for _, v in eq), len(eq)))
g6, ok6 = [], True
for r in (1, 2):
    j = load("L_h12ad_%d" % r)
    try:
        fe = (j["memory"]["total"] - {x["mark"]: x["used"] for x in j["memory"]["used"]}["end"]) / 2**20
        fm = 24564 - max(int(x) for x in open(os.path.join(q, "L_h12ad_%d.mem" % r)) if x.strip().isdigit())
    except (TypeError, OSError, ValueError, KeyError): fe, fm = -1.0, -1
    ok6 = ok6 and fe >= 4096 and fm >= 4096
    g6.append("round %d free at end %.1f MiB, whole-run minimum %d MiB" % (r, fe, fm))
res["G6"] = (ok6, ", ".join(g6))
tot = {a: [0.0, 0] for a in ("h12ad", "h11ad")}; e2 = {a: 0.0 for a in tot}; per = []; n8 = 0
for n in runs:
    x, c = load(n % "h12ad"), load(n % "h11ad")
    if not (x and c): continue
    n8 += 1
    for a, v in (("h12ad", x), ("h11ad", c)):
        tot[a][0] += v["spec"]["decode_ms"]; tot[a][1] += len(v["spec"]["rounds"])
        if n.startswith("L_"): e2[a] += v["spec"]["prefill_ms"] + v["spec"]["decode_ms"]
    per.append("%s %.3f / %.3f" % (n % "", x["spec"]["decode_ms"] / len(x["spec"]["rounds"]), c["spec"]["decode_ms"] / len(c["spec"]["rounds"])))
mr = {a: (v[0] / v[1] if v[1] else 0.0) for a, v in tot.items()}
ok8a = n8 == 10 and mr["h12ad"] <= 1.02 * mr["h11ad"]
pb = prev.get("G8", "")
mb = re.search(r"\(b\) plain ms per step (.*?); \(c\)", pb)
okb = True
if mb:
    for x, y in re.findall(r"doc_\d+ ([\d.]+) vs ([\d.]+)", mb.group(1)): okb = okb and float(x) <= 1.02 * float(y)
else: okb = False
ok8c = n8 == 10 and e2["h12ad"] <= e2["h11ad"]
res["G8"] = (ok8a and okb and ok8c, "(a) ms per round %.3f vs %.3f (%+.1f%%); (b) carried from P6: %s; (c) L 204,800 prefill + decode, both rounds %.0f vs %.0f ms; per run h12b / h11b ms per round: %s" % (
    mr["h12ad"], mr["h11ad"], (mr["h12ad"] / mr["h11ad"] - 1) * 100 if mr["h11ad"] else 0, mb.group(1) if mb else "missing", e2["h12ad"], e2["h11ad"], ", ".join(per)))
for k2 in sorted(res, key=lambda s: int(s[1:])): print(k2, "PASS" if res[k2][0] else "FAIL", res[k2][1])
print("P6b", "PASS" if all(v[0] for v in res.values()) and len(res) == 10 else "FAIL")
PY
log "verdict: $(tr '\n' '|' < "$Q/verdict.txt")"
log "P6B_DONE"
