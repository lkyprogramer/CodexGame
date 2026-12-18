#!/usr/bin/env bash
# L4 HQ42 (v3.0.435): B-class quality probe for six- and five-bit dense trunk values (fork 1224596, ASTRAL_Q4_DENSE_LOW: the gdn,
# qsa, shared and ple groups quantised per block of 32 with d = amax / 31 or amax / 15, stored as Q8_0; every kernel unchanged, so
# this measures quality only: the bytes, and so the speed, are those of production until a packed format exists).
# Same binary F for all arms:
#   A   the production run.sh environment (v3.0.433: PF_F16S, TOPK5)
#   T6  A + ASTRAL_Q4_DENSE_LOW=gdn,qsa,shared,ple                     T5  T6 + ASTRAL_Q4_DENSE_LOW_MAX=15
# Quality (HX31's E phase): evalset.py F1,F2,F3,NEG seeds 0-19 (items sha e17a51e5...), greedy 420 items and think (seeds 0-4)
# 105 items, max_tokens 4096, one server per arm, order A T6 T5.
# Decided before the run, for each of T6 and T5 against A (as HX40's EQ1 / EQ2):
#   EQ1 greedy: b = items A passes and T does not, c the reverse: b - c <= 1.64 sqrt(b + c), and pass(T) >= pass(A) - 8;
#   EQ2 think: pass(T) >= pass(A) - 3.
#   An arm that passes both goes on to the packed format (decode reads the low-bit planes) and then to a full HX gate with speed.
# Also reported: each arm's passes on the fixed anchor (HX36 T's answers: greedy 349, think 97) and A against HX39 T.
# usage (from $LAB): (setsid bash scratch/q4_hq42_gate.sh <package commit> <binary name> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/hq42_gate"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; F="$LAB/runs/q4/bin/${2:?binary}"
CORPUS="$LAB/runs/t17/inputs/corpus.txt"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
PROD=openclaw-qwen38-next.service
cd "$LAB" || exit 1
[ -x "$F" ] || { log "missing binary"; exit 1; }
cp "$LAB/scratch/vocab_freq64k.txt" "$Q/" || exit 1
mkdir -p "$Q/hx36_anchor" && cp "$LAB/scratch/hx36_anchor/eq_greedy_T.jsonl" "$LAB/scratch/hx36_anchor/eq_think_T.jsonl" "$Q/hx36_anchor/" || exit 1
EV="$LAB/scratch/evalset"
python3 -IB "$EV/evalset.py" build --family F1,F2,F3,NEG --seeds 0-19 --out "$Q/items.jsonl" > "$Q/build.txt" 2>&1
grep -q e17a51e5c46696164626524c917cf477376d6dba652a4866a0d425a81699628a "$Q/build.txt" || { log "items sha mismatch"; exit 1; }
python3 -IB - "$Q" <<'PY'
import json, sys
q = sys.argv[1]
with open(q + "/items5.jsonl", "w") as o:
    for l in open(q + "/items.jsonl"):
        if json.loads(l)["seed"] < 5: o.write(l)
PY
log "package $PC; F $(sha256sum "$F" | cut -c1-16); vocab $(sha256sum "$Q/vocab_freq64k.txt" | cut -c1-16)"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" "$D"/*.safetensors > /dev/null; log "page cache: read in $(( $(date +%s) - t0 )) s"
export CUDA_MODULE_LOADING=EAGER
for v in $(compgen -v ASTRAL_); do unset "$v"; done
GUARD_BAD=0
finish() {
  if [ "$GUARD_BAD" = 0 ]; then sudo -n /usr/bin/systemctl start "$PROD"; log "prod start rc=$? ($(systemctl is-active "$PROD"))"
  else log "guard failed: production left stopped"; fi
}
g() { guard > "$Q/guard_$1.txt" 2>&1 || { GUARD_BAD=1; log "guard rc=3 at $1"; exit 3; }; }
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
H17="$H16 ASTRAL_GDN_R8U=4"; H18="$H17 ASTRAL_Q4_BF16_MW=1"
SD="ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_DRAFT_FLOOR=0.35"
OV="$MODELS/qwen4/swift-attn-overlay@b4be5d4"
[ -s "$OV/MANIFEST.json" ] || { log "no overlay"; exit 1; }
armenv() {
  local e="$H18 $SD ASTRAL_Q4_REUSE=1 ASTRAL_Q4_REUSE_CK=8192 ASTRAL_Q4_TOK_CACHE=1 ASTRAL_Q4_DFEED_TAIL=1 ASTRAL_Q4_TOK_PAR=1 ASTRAL_Q4_REUSE_TAIL=2 ASTRAL_Q4_GPU_SAMPLE=1 ASTRAL_Q4_SPEC_SAMPLE=1 ASTRAL_Q4_PLE_WARM=1 ASTRAL_Q4_TOK_PAR_MIN=16384 ASTRAL_Q4_TOK_PREFIX=1 ASTRAL_Q4_REUSE_END=256 ASTRAL_Q4_PF_NL0=1 ASTRAL_Q4_REUSE_END_IN=1 ASTRAL_Q4_REUSE_END_IN_MIN=65536 ASTRAL_Q4_DFEED_LAST=1"
  e="$e ASTRAL_Q4_OVERLAY=$OV ASTRAL_GDN_R8U=5 ASTRAL_Q4_HC_MIX64=1 ASTRAL_Q4_PARK=3400 ASTRAL_CLAMP_MAX_TOKENS=1"
  e="$e ASTRAL_Q4_IQ_MRX=1 ASTRAL_Q4_TOPK_SEG=1 ASTRAL_Q4_DRAFT_ATTN2=1 ASTRAL_Q4_DRAFT_VOCAB=$Q/vocab_freq64k.txt ASTRAL_Q4_PAR=1"
  e="$e ASTRAL_Q4_IQ_DQ=1 ASTRAL_Q4_ROUTER_FUSE=2 ASTRAL_Q4_AHEAD_V=16 ASTRAL_Q4_AHEAD_VMAX=3 ASTRAL_Q4_HEAD=hybrid ASTRAL_Q4_PF_F16S=1"
  e="$e ASTRAL_Q4_TOPK5=1"
  case $1 in A) echo "$e" ;; T6) echo "$e ASTRAL_Q4_DENSE_LOW=gdn,qsa,shared,ple" ;; T5) echo "$e ASTRAL_Q4_DENSE_LOW=gdn,qsa,shared,ple ASTRAL_Q4_DENSE_LOW_MAX=15" ;; esac
}
arm() {  # arm, round
  local a=$1 r=$2 SP up used
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$a $r: GPU busy ($used MiB used)"; return; }
  env $(armenv $a) ASTRAL_REQUEST_LOG="$Q/reqlog_${a}_$r.jsonl" "$F" serve-qwen4 "$M" --draft "$D" --ctx 206848 --tmax 4096 --port 8794 > "$Q/serve_${a}_$r.log" 2>&1 &
  SP=$!
  up=1; for _ in $(seq 1 600); do curl -sf localhost:8794/health > /dev/null && { up=0; break; }; kill -0 $SP 2>/dev/null || break; sleep 1; done
  if [ $up = 0 ]; then
    log "$a r$r up: $(grep -E 'loaded|proposing' "$Q/serve_${a}_$r.log" | cut -c1-220 | tr '\n' ' ')"
    if [ "$r" = 1 ]; then
      nice -n 10 python3 -IB "$EV/evalset_run.py" http://localhost:8794 "$Q/items.jsonl" "$Q/eq_greedy_$a.jsonl" --mode greedy --max-tokens 4096 > "$Q/eq_greedy_$a.txt" 2>&1
      log "$a r$r evalset greedy rc=$?: $(grep -c '"grade": "pass"' "$Q/eq_greedy_$a.jsonl") pass of $(wc -l < "$Q/eq_greedy_$a.jsonl")"
      nice -n 10 python3 -IB "$EV/evalset_run.py" http://localhost:8794 "$Q/items5.jsonl" "$Q/eq_think_$a.jsonl" --mode think --max-tokens 4096 > "$Q/eq_think_$a.txt" 2>&1
      log "$a r$r evalset think rc=$?: $(grep -c '"grade": "pass"' "$Q/eq_think_$a.jsonl") pass of $(wc -l < "$Q/eq_think_$a.jsonl")"
    fi
  else log "$a r$r: server did not come up: $(tail -2 "$Q/serve_${a}_$r.log" | tr '\n' ' ')"; fi
  kill $SP 2>/dev/null; wait $SP 2>/dev/null
  g "${a}_$r"
}
g before
trap finish EXIT
sudo -n /usr/bin/systemctl stop "$PROD"; log "prod stop rc=$?"
for i in $(seq 90); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB used)"; exit 1; }
arm A 1; arm T6 1; arm T5 1
g after
python3 -IB - "$Q" "$LAB/runs/q4/hux39_gate" "$Q/hx36_anchor" > "$Q/verdict.txt" 2>&1 <<'PY'
import json, math, os, sys
q, h39, h36 = sys.argv[1:4]
def lines(p):
    try: return [json.loads(l) for l in open(p) if l.strip()]
    except (OSError, ValueError): return []
EQ = {(a, m): {x["id"]: x for x in lines(os.path.join(q, "eq_%s_%s.jsonl" % (m, a)))} for a in ("A", "T6", "T5") for m in ("greedy", "think")}
ok = {}
for t in ("T6", "T5"):
    ga, gt = EQ[("A", "greedy")], EQ[(t, "greedy")]
    ids = sorted(set(ga) & set(gt))
    pa = sum(ga[i]["grade"] == "pass" for i in ids); pt = sum(gt[i]["grade"] == "pass" for i in ids)
    b = sum(ga[i]["grade"] == "pass" and gt[i]["grade"] != "pass" for i in ids); c = sum(gt[i]["grade"] == "pass" and ga[i]["grade"] != "pass" for i in ids)
    same = sum(ga[i]["content_sha"] == gt[i]["content_sha"] for i in ids)
    eq1 = len(ids) == 420 and len(ga) == 420 and len(gt) == 420 and b - c <= 1.64 * math.sqrt(b + c) and pt >= pa - 8
    print("%s EQ1" % t, "PASS" if eq1 else "FAIL", "greedy %d items: pass A %d %s %d; b %d c %d (limit %.2f); identical answers %d" % (len(ids), pa, t, pt, b, c, 1.64 * math.sqrt(b + c), same))
    ta, tt = EQ[("A", "think")], EQ[(t, "think")]
    tids = sorted(set(ta) & set(tt))
    qa_ = sum(ta[i]["grade"] == "pass" for i in tids); qt_ = sum(tt[i]["grade"] == "pass" for i in tids)
    eq2 = len(tids) == 105 and len(ta) == 105 and len(tt) == 105 and qt_ >= qa_ - 3
    print("%s EQ2" % t, "PASS" if eq2 else "FAIL", "think %d items: pass A %d %s %d; identical answers %d" % (len(tids), qa_, t, qt_, sum(ta[i]["content_sha"] == tt[i]["content_sha"] for i in tids)))
    ok[t] = eq1 and eq2
    bt = {}
    for i in ids:
        k = (ga[i]["task"], ga[i]["depth"])
        v = bt.setdefault(k, [0, 0, 0])
        v[0] += 1; v[1] += ga[i]["grade"] == "pass"; v[2] += gt[i]["grade"] == "pass"
    for k in sorted(bt): print("  %s greedy %s %s: n %d pass A %d %s %d" % (t, k[0], k[1], bt[k][0], bt[k][1], t, bt[k][2]))
for name, d in (("HX36_T", h36), ("HX39_T", h39)):
    for m in ("greedy", "think"):
        ref = {x["id"]: x for x in lines(os.path.join(d, "eq_%s_T.jsonl" % m))}
        if not ref: print("ANCHOR %s %s: missing" % (name, m)); continue
        rp = sum(x["grade"] == "pass" for x in ref.values())
        for a in ("A", "T6", "T5"):
            x = EQ[(a, m)]; common = sorted(set(ref) & set(x))
            b = sum(ref[i]["grade"] == "pass" and x[i]["grade"] != "pass" for i in common); c = sum(x[i]["grade"] == "pass" and ref[i]["grade"] != "pass" for i in common)
            print("ANCHOR %s %s: ref pass %d; %s pass %d, b %d c %d, identical %d of %d" % (name, m, rp, a, sum(x[i]["grade"] == "pass" for i in common), b, c, sum(ref[i]["content_sha"] == x[i]["content_sha"] for i in common), len(common)))
print("HQ42", " ".join("%s %s" % (t, "PASS" if ok[t] else "FAIL") for t in ("T6", "T5")))
PY
log "verdict: $(grep -E '^(T6|T5|ANCHOR|HQ42)' "$Q/verdict.txt" | tr '\n' '|' | cut -c1-1800)"
log "HQ42_DONE"
