#!/usr/bin/env bash
# L4 HX54 (v3.0.448): B-class deploy gate for ASTRAL_Q4_IDX_K16=1 (fork 427567e): the indexer's block keys stored as f16, so the
# decode / verify block scores read half the bytes and see f16-rounded keys (prefill scores keep their bits: they already round the
# keys to f16). Window 59 (qwen4-prof, steady, ABBA): 204800 plain 5.49 -> 5.22 ms, width 1 5.15 -> 4.95, width 3 7.13 -> 7.01,
# width 8 unchanged; 8192 within noise. Selftest 863/0 (blocks16 = f16 of the f32 keys; rt16 / mma16 bit for bit on rounded keys).
# Same binary F for both arms:
#   A  the production run.sh environment (v3.0.445: ... + DENSE_TC_MIN=2 + HC_MIX_TC=2 + BF16_TC_MIN=2)
#   T  A + ASTRAL_Q4_IDX_K16=1
# Quality (rounds A1 and T1): evalset.py F1,F2,F3,NEG seeds 0-19 (items sha e17a51e5...), greedy 420 items and think (seeds 0-4)
# 105 items, max_tokens 4096. Speed: rounds A1 T1 T2 A2, q4_http_dec.py at 32768 and 204800 tokens, 12 questions on the document
# each (greedy, max_tokens 256, tags hx50-r1 / r2), and the round-1 server request logs.
# Decided before the run (the change is verify cost only):
#   EQ1 greedy evalset: b = items A passes and T does not, c the reverse: b - c <= 1.64 sqrt(b + c), and pass(T) >= pass(A) - 8;
#   EQ2 think evalset: pass(T) >= pass(A) - 3;
#   HS1a requests whose output tokens are identical in both arms (at least 20; short evalset prompts, where the change saves
#        almost nothing): decode ms per round T/A <= 1.00 and rounds T/A <= 1.03 (no regression);
#   HS1b all paired spec requests: decode ms per output token T/A <= 1.00; the 24-answer dec rate T/A <= 1.02 at each size (coarse);
#   HS1c the long-context gain: at 204800 the 24-answer dec rate T/A <= 0.985 and the server spec ms per round T/A <= 0.985 (both
#        rounds pooled); at 32768 both T/A <= 1.01.
# HX54b (declared after HX54 HOLD on its HS1a <= 0.99, which only saw short prompts: 0.9937 with 204800 dec 0.9631; a fresh run of
# both arms decides).
#   HS2 every dec request 200, finish stop or length, no stream error, in every round;
#   HS3 first valid output, median over the rounds: first request T <= 1.01 A + 10 ms, follow-ups T <= 1.02 A + 10 ms, at each size.
#   T deploys on EQ1 + EQ2 + HS1-HS3 (no EQR: B class; A's answers against HX53 T's are reported as A_REPRO).
# Production stays stopped afterwards (user, 2026-12-15: until told to restore).
# usage (from $LAB): (setsid bash scratch/q4_hux54_gate.sh <package commit> <binary name> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/hux54b_gate"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; F="$LAB/runs/q4/bin/${2:?binary}"
CORPUS="$LAB/runs/t17/inputs/corpus.txt"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
PROD=openclaw-qwen38-next.service
cd "$LAB" || exit 1
[ -x "$F" ] || { log "missing binary"; exit 1; }
cp "$LAB/scratch/vocab_freq64k.txt" "$Q/" || exit 1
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
  if [ "$GUARD_BAD" = 0 ]; then log "production left stopped ($(systemctl is-active "$PROD"))"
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
  e="$e ASTRAL_Q4_TOPK5=1 ASTRAL_Q4_DENSE_LOW=gdn,qsa,shared,ple ASTRAL_Q4_DENSE_Q6=1"
  e="$e ASTRAL_Q4_IQ_DQ3=1"
  e="$e ASTRAL_Q4_SNAP_BATCH=1 ASTRAL_Q4_REC_DIRECT=1 ASTRAL_Q4_DENSE_TC_MIN=2 ASTRAL_Q4_HC_MIX_TC=2 ASTRAL_Q4_BF16_TC_MIN=2"
  case $1 in A) echo "$e" ;; T) echo "$e ASTRAL_Q4_IDX_K16=1" ;; esac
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
    for n in 32768 204800; do
      timeout 3600 python3 -IB scratch/q4_http_dec.py http://localhost:8794 "$CORPUS" $n "hx54b-r$r-$n" "$Q/dec_${a}_$r.jsonl" --n 12 --max-tokens 256 >> "$Q/dec.err" 2>&1
      log "$a r$r dec $n rc=$?"
    done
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
arm A 1; arm T 1; arm T 2; arm A 2
g after
python3 -IB - "$Q" "$LAB/runs/q4/hux53_gate" > "$Q/verdict.txt" 2>&1 <<'PY'
import json, math, os, statistics, sys
q, h52 = sys.argv[1], sys.argv[2]
RS = (1, 2)
def lines(p):
    try: return [json.loads(l) for l in open(p) if l.strip()]
    except (OSError, ValueError): return []
D = {(a, r): lines(os.path.join(q, "dec_%s_%d.jsonl" % (a, r))) for a in "AT" for r in RS}
def fine(x): return x["status"] == 200 and x.get("finish") in ("stop", "length") and not x.get("error")
n_ok = {k: (len(v), sum(fine(x) for x in v), sum(fine(x) and not x["ok"] for x in v)) for k, v in D.items()}
ok2 = all(n == 24 and o == 24 for n, o, _ in n_ok.values())
print("HS2", "PASS" if ok2 else "FAIL", "records (n, fine, short) %s" % n_ok)
ok1, over, rat = True, [], {}
for n in (32768, 204800):
    agg = {}
    for a in "AT":
        xs = [x for r in RS for x in D[(a, r)] if x["tokens_target"] == n and x["ok"] and x.get("first_valid_ms") is not None and x.get("usage")]
        dms = sum(x["total_ms"] - x["first_valid_ms"] for x in xs)
        dtk = sum(x["usage"]["completion_tokens"] - 1 for x in xs)
        agg[a] = (dms / dtk if dtk else None, len(xs), dtk)
    ratio = agg["T"][0] / agg["A"][0] if agg["A"][0] and agg["T"][0] else None
    ok1 = ok1 and ratio is not None and ratio <= 1.02
    rat[n] = ratio
    print("  %d: decode ms/token A %.3f (%d answers, %d tokens) T %.3f (%d answers, %d tokens) ratio %s" % (n, agg["A"][0] or 0, agg["A"][1], agg["A"][2], agg["T"][0] or 0, agg["T"][1], agg["T"][2], ratio and round(ratio, 4)))
    for which, sel, fac, slack in (("first", lambda x: x["q"] == 0, 1.01, 10.0), ("follow-up", lambda x: x["q"] > 0, 1.02, 10.0)):
        med = {}
        for a in "AT":
            per = [statistics.median([x["first_valid_ms"] for x in D[(a, r)] if x["tokens_target"] == n and sel(x) and x.get("first_valid_ms") is not None] or [float("nan")]) for r in RS]
            med[a] = statistics.median(per)
        if not (med["T"] <= fac * med["A"] + slack): over.append("%d %s %.0f vs %.0f" % (n, which, med["T"], med["A"]))
        print("  %d %s request first valid: T %.0f vs A %.0f ms" % (n, which, med["T"], med["A"]))
def ends(p): return [x["data"] for x in lines(p) if x.get("event") == "request_end"]
RA, RT = ends(os.path.join(q, "reqlog_A_1.jsonl")), ends(os.path.join(q, "reqlog_T_1.jsonl"))
paired = len(RA) == len(RT) and len(RA) > 500 and all(a.get("prompt_tokens") == b.get("prompt_tokens") for a, b in zip(RA, RT))
sp = [(a, b) for a, b in zip(RA, RT) if a.get("mode") == "spec" and b.get("mode") == "spec"]
same = [(a, b) for a, b in sp if a.get("tokens") == b.get("tokens")]
ma, mt = sum(a["decode_ms"] for a, _ in same), sum(b["decode_ms"] for _, b in same)
ra, rt = sum(a["rounds"] for a, _ in same), sum(b["rounds"] for _, b in same)
ta, tt = sum(len(a["tokens"]) for a, _ in sp), sum(len(b["tokens"]) for _, b in sp)
da, dt = sum(a["decode_ms"] for a, _ in sp), sum(b["decode_ms"] for _, b in sp)
h1a = paired and len(same) >= 20 and ma > 0 and ra > 0 and rt > 0 and (mt / rt) <= 1.00 * (ma / ra) and rt <= 1.03 * ra
h1b = paired and ta > 0 and tt > 0 and da > 0 and (dt / tt) <= 1.00 * (da / ta)
print("HS1a", "PASS" if h1a else "FAIL", "paired %s; identical outputs: %d requests, %d tokens; decode ms A %.0f T %.0f (%.4f); rounds A %d T %d (%.4f); ms per round T/A %.4f" % (paired, len(same), sum(len(a["tokens"]) for a, _ in same), ma, mt, mt / ma if ma else 0, ra, rt, rt / ra if ra else 0, (mt / rt) / (ma / ra) if ma and ra and rt else 0))
print("HS1b", "PASS" if h1b else "FAIL", "all %d paired spec requests: decode ms/token A %.4f (%d tokens) T %.4f (%d tokens), ratio %.4f" % (len(sp), da / max(ta, 1), ta, dt / max(tt, 1), tt, (dt / max(tt, 1)) / (da / ta) if ta and da else 0))
ok1 = ok1 and h1a and h1b
print("HS1", "PASS" if ok1 else "FAIL", "HS1a + HS1b, dec answers T/A <= 1.02 at both sizes")
print("HS3", "PASS" if not over else "FAIL", "over: %s" % (over or "none"))
EQ = {}
for a in "AT":
    for m in ("greedy", "think"):
        EQ[(a, m)] = {x["id"]: x for x in lines(os.path.join(q, "eq_%s_%s.jsonl" % (m, a)))}
ga, gt = EQ[("A", "greedy")], EQ[("T", "greedy")]
ids = sorted(set(ga) & set(gt))
pa = sum(ga[i]["grade"] == "pass" for i in ids); pt = sum(gt[i]["grade"] == "pass" for i in ids)
b = sum(ga[i]["grade"] == "pass" and gt[i]["grade"] != "pass" for i in ids); c = sum(gt[i]["grade"] == "pass" and ga[i]["grade"] != "pass" for i in ids)
same = sum(ga[i]["content_sha"] == gt[i]["content_sha"] for i in ids)
eq1 = len(ids) == 420 and len(ga) == 420 and len(gt) == 420 and b - c <= 1.64 * math.sqrt(b + c) and pt >= pa - 8
print("EQ1", "PASS" if eq1 else "FAIL", "greedy %d items: pass A %d T %d; b %d c %d (limit %.2f); identical answers %d" % (len(ids), pa, pt, b, c, 1.64 * math.sqrt(b + c), same))
bt = {}
for i in ids:
    k = (ga[i]["task"], ga[i]["depth"])
    v = bt.setdefault(k, [0, 0, 0])
    v[0] += 1; v[1] += ga[i]["grade"] == "pass"; v[2] += gt[i]["grade"] == "pass"
for k in sorted(bt): print("  greedy %s %s: n %d pass A %d T %d" % (k[0], k[1], *bt[k]))
ta, tt = EQ[("A", "think")], EQ[("T", "think")]
tids = sorted(set(ta) & set(tt))
qa_ = sum(ta[i]["grade"] == "pass" for i in tids); qt_ = sum(tt[i]["grade"] == "pass" for i in tids)
tsame = sum(ta[i]["content_sha"] == tt[i]["content_sha"] for i in tids)
eq2 = len(tids) == 105 and len(ta) == 105 and len(tt) == 105 and qt_ >= qa_ - 3
print("EQ2", "PASS" if eq2 else "FAIL", "think %d items: pass A %d T %d; identical answers %d" % (len(tids), qa_, qt_, tsame))
for m in ("greedy", "think"):
    ref = {x["id"]: x for x in lines(os.path.join(h52, "eq_%s_T.jsonl" % m))}
    for arm in "AT":
        a = EQ[(arm, m)]
        common = sorted(set(ref) & set(a))
        print("%s_REPRO_%s" % (arm, m.upper()), "%d of %d answers equal HX53 T (v3.0.445 production)" % (sum(ref[i]["content_sha"] == a[i]["content_sha"] for i in common), len(common)))
import glob
agg = {}
for f in sorted(glob.glob(os.path.join(q, "reqlog_*_*.jsonl"))):
    arm = os.path.basename(f).split("_")[1]
    for x in lines(f):
        d = x.get("data") or {}
        if x.get("event") != "request_end" or d.get("mode") != "spec" or d.get("prompt_tokens", 0) < 20000: continue
        a = agg.setdefault((arm, 32768 if d["prompt_tokens"] < 100000 else 204800), [0.0, 0, 0])
        a[0] += d["decode_ms"]; a[1] += d["rounds"]; a[2] += len(d.get("tokens") or [])
for k in sorted(agg):
    dm, rd, tk = agg[k]
    print("SPEC_SERVER %s %d: rounds %d tokens %d ms/round %.3f tokens/round %.3f" % (k[0], k[1], rd, tk, dm / max(rd, 1), tk / max(rd, 1)))
def mpr(arm, n):
    v = agg.get((arm, n))
    return v[0] / v[1] if v and v[1] else None
h1c = True
for n, lim in ((204800, 0.985), (32768, 1.01)):
    sa, st = mpr("A", n), mpr("T", n)
    sr = st / sa if sa and st else None
    dr = rat.get(n)
    ok = sr is not None and dr is not None and sr <= lim and dr <= lim
    h1c = h1c and ok
    print("HS1c_%d" % n, "PASS" if ok else "FAIL", "server ms/round T/A %s, dec ms/token T/A %s (limit %.3f)" % (sr and round(sr, 4), dr and round(dr, 4), lim))
print("HS1c", "PASS" if h1c else "FAIL")
print("HX54b", "DEPLOY" if ok1 and h1c and ok2 and not over and eq1 and eq2 else "HOLD")
PY
log "verdict: $(grep -E '^(HS|EQ|[AT]_REPRO|HX54b|SPEC)' "$Q/verdict.txt" | tr '\n' '|' | cut -c1-1800)"
log "HX54B_DONE"
