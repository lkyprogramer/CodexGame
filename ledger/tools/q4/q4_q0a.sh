#!/usr/bin/env bash
# Q0a (v3.0.450): the looped trunk on the production binary. Production is stopped (user, 2026-12-15) and stays stopped.
# Items: evalset.py F1,F2,F3 seed 0 at the default depths (20 items) greedy (max_tokens 4096), and the 8 items of depths 16/32 (F1),
# 6/8 (F2), 4/6 (F3) in think mode (reasoning_effort high, max_tokens 6144).
# Arms, one server each, binary F:
#   P   the production run.sh environment with the draft (ctx 206848): the deployed speed reference
#   S   P's kernel environment without the draft / reuse / park words (DRAFT_VOCAB stays: HEAD=hybrid reads it), --no-draft,
#       ctx 32768 (the loop arms' stock)
#   L1  S + --loop v2.2 --passes 1; I0: every reply equals S's (content sha), else the loop line is BLOCKED on this binary
#   L2  --passes 2, L3 --passes 3: replies and speed
# If S or L1 does not come up, the arms are repeated with the LQ-R03 environment (fork 26's E) and that is reported.
# Q0c: a third argument names words to drop as well (e.g. PF_F16S: session.rs keeps the 16-bit prefill streams off a looped plan,
# so the production environment's stock prefill differs from L1's); it waits for Q0a, skips P and the LQ-R03 retry, and writes
# runs/q4/q0a_<words>.
# usage (from $LAB): (setsid bash scratch/q4_q0a.sh <package commit> <binary name> [PF_F16S|...] > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
X=${3:-}
Q="$LAB/runs/q4/q0a${X:+_$X}"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
if [ -n "$X" ]; then
  for _ in $(seq 1 720); do grep -q -E "Q0A_DONE|guard rc=3" "$LAB/runs/q4/q0a/STATUS" 2>/dev/null && break; sleep 30; done
  grep -q Q0A_DONE "$LAB/runs/q4/q0a/STATUS" 2>/dev/null || { echo "Q0a did not finish" >> "$Q/STATUS"; exit 1; }
fi
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; F="$LAB/runs/q4/bin/${2:?binary}"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
LQ="$LAB/dl_lq_v22"; PROD=openclaw-qwen38-next.service; EV="$LAB/scratch/evalset"
cd "$LAB" || exit 1
[ -x "$F" ] && [ -s "$LQ/ckpt_best.safetensors" ] || { log "missing binary or adapter"; exit 1; }
cp "$LAB/scratch/vocab_freq64k.txt" "$Q/" || exit 1
python3 -IB "$EV/evalset.py" selftest > "$Q/selftest.txt" 2>&1 || { log "evalset selftest failed"; exit 1; }
python3 -IB "$EV/evalset.py" build --family F1,F2,F3 --seeds 0 --out "$Q/items.jsonl" > "$Q/build.txt" 2>&1 || exit 1
python3 -IB - "$Q" <<'PY'
import json, sys
q = sys.argv[1]
keep = {("F1.perm", 16), ("F1.perm", 32), ("F1.reg", 16), ("F1.reg", 32), ("F2", 6), ("F2", 8), ("F3", 4), ("F3", 6)}
with open(q + "/items_think.jsonl", "w") as o:
    for l in open(q + "/items.jsonl"):
        it = json.loads(l)
        if (it["meta"]["task"], it["depth"]) in keep: o.write(l)
PY
log "package $PC; F $(sha256sum "$F" | cut -c1-16); items $(wc -l < "$Q/items.jsonl") think $(wc -l < "$Q/items_think.jsonl"); prod $(systemctl is-active "$PROD")"
[ "$(systemctl is-active "$PROD")" = active ] && { log "production is running: not touching it"; exit 1; }
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" "$D"/*.safetensors "$LQ"/* > /dev/null; log "page cache: read in $(( $(date +%s) - t0 )) s"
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
  echo "$e"
}

lenv() { armenv | tr ' ' '\n' | grep -v -E '^ASTRAL_Q4_(REUSE|PARK|DRAFT=|DRAFT_FLOOR|DRAFT_ATTN2|DFEED|SPEC_SAMPLE)' | grep -v -E "^ASTRAL_Q4_(${X:-NONE})=" | tr '\n' ' '; }
OV="$MODELS/qwen4/swift-attn-overlay@b4be5d4"
E26="$H18 ASTRAL_Q4_ARENA=1 ASTRAL_Q4_PF_NL0=1 ASTRAL_Q4_OVERLAY=$OV ASTRAL_GDN_R8U=5 ASTRAL_Q4_HC_MIX64=1 ASTRAL_Q4_GPU_SAMPLE=1"
arm() {  # name, env words, serve words...
  local a=$1 e=$2 SP up used; shift 2
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$a: GPU busy ($used MiB used)"; return 1; }
  env $e "$F" serve-qwen4 "$M" --tmax 4096 --port 8794 "$@" > "$Q/serve_$a.log" 2>&1 &
  SP=$!
  up=1; for _ in $(seq 1 900); do curl -sf localhost:8794/health > /dev/null && { up=0; break; }; kill -0 $SP 2>/dev/null || break; sleep 1; done
  if [ $up = 0 ]; then
    log "$a up: $(grep -E 'loaded|looped|proposing' "$Q/serve_$a.log" | cut -c1-200 | tr '\n' ' ')"
    nice -n 10 python3 -IB "$EV/evalset_run.py" http://localhost:8794 "$Q/items.jsonl" "$Q/greedy_$a.jsonl" --mode greedy --max-tokens 4096 > "$Q/greedy_$a.txt" 2>&1
    log "$a greedy rc=$?: $(grep -c '"grade": "pass"' "$Q/greedy_$a.jsonl") pass of $(wc -l < "$Q/greedy_$a.jsonl")"
    nice -n 10 python3 -IB "$EV/evalset_run.py" http://localhost:8794 "$Q/items_think.jsonl" "$Q/think_$a.jsonl" --mode think --max-tokens 6144 > "$Q/think_$a.txt" 2>&1
    log "$a think rc=$?: $(grep -c '"grade": "pass"' "$Q/think_$a.jsonl") pass of $(wc -l < "$Q/think_$a.jsonl")"
  else log "$a: server did not come up: $(tail -3 "$Q/serve_$a.log" | cut -c1-300 | tr '\n' ' ')"; fi
  kill $SP 2>/dev/null; wait $SP 2>/dev/null
  g "$a"
  return $up
}
i0() {  # stock arm, loop arm
  python3 -IB - "$Q" "$1" "$2" <<'PY'
import json, sys
q, s, l = sys.argv[1:4]
def ld(p):
    try: return {r["id"]: r["content_sha"] for r in map(json.loads, open(p))}
    except OSError: return {}
bad, n = [], 0
for m in ("greedy", "think"):
    a, b = ld("%s/%s_%s.jsonl" % (q, m, s)), ld("%s/%s_%s.jsonl" % (q, m, l))
    n += len(b)
    bad += ["%s:%s" % (m, k) for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)]
print("I0 %s vs %s: %d replies, differing %d %s" % (s, l, n, len(bad), bad[:6]))
print("PASS" if n == 28 and not bad else "FAIL")
PY
}
g before
[ -z "$X" ] && arm P "$(armenv)" --draft "$D" --ctx 206848
S=S; L=L1; EL="$(lenv)"; echo "$EL" | tr ' ' '\n' | sed "s#=$LAB/.*#=<path>#" > "$Q/env_S.txt"
if ! arm S "$EL" --no-draft --ctx 32768 && [ -z "$X" ]; then S=S26; L=L1_26; EL="$E26"; arm S26 "$EL" --no-draft --ctx 32768; fi
arm "$L" "$EL" --no-draft --ctx 32768 --loop "$LQ" --passes 1
i0 "$S" "$L" > "$Q/I0.txt" 2>&1; log "$(head -1 "$Q/I0.txt" | cut -c1-300)"
if [ "$(tail -1 "$Q/I0.txt")" != PASS ] && [ -n "$X" ]; then
  log "I0 FAIL with $X dropped: BLOCKED"; g after; log "Q0A_DONE"; exit 0
fi
if [ "$(tail -1 "$Q/I0.txt")" != PASS ] && [ "$S" = S ]; then
  log "I0 FAIL on the production environment: retrying with the LQ-R03 environment"
  S=S26; L=L1_26; EL="$E26"
  arm S26 "$EL" --no-draft --ctx 32768; arm L1_26 "$EL" --no-draft --ctx 32768 --loop "$LQ" --passes 1
  i0 S26 L1_26 > "$Q/I0_26.txt" 2>&1; log "$(head -1 "$Q/I0_26.txt" | cut -c1-300)"
  [ "$(tail -1 "$Q/I0_26.txt")" = PASS ] || { log "I0 FAIL on both environments: BLOCKED"; g after; log "Q0A_DONE"; exit 0; }
fi
log "loop arms on env $S"
arm L2 "$EL" --no-draft --ctx 32768 --loop "$LQ" --passes 2
arm L3 "$EL" --no-draft --ctx 32768 --loop "$LQ" --passes 3
g after
python3 -IB - "$Q" > "$Q/summary.txt" 2>&1 <<'PY'
import glob, json, os, sys
q = sys.argv[1]
print("%-8s %-7s %4s %5s %9s %9s %8s" % ("arm", "mode", "n", "pass", "tokens", "secs", "tok/s"))
for p in sorted(glob.glob(q + "/*_*.jsonl")):
    m, a = os.path.basename(p)[:-6].split("_", 1)
    if m not in ("greedy", "think"): continue
    rs = [json.loads(l) for l in open(p)]
    tok = sum(r["completion_tokens"] or 0 for r in rs); sec = sum(r["secs"] for r in rs)
    print("%-8s %-7s %4d %5d %9d %9.1f %8.1f" % (a, m, len(rs), sum(r["grade"] == "pass" for r in rs), tok, sec, tok / sec if sec else 0))
PY
log "Q0A_DONE"
