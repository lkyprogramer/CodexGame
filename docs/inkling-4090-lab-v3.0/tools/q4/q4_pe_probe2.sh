#!/usr/bin/env bash
# Q4-21 P-E probe 2 (exploration, no verdict). Probe 1: no first-server penalty without a build before it (A vs B +70 / +148 ms), but
# loading the server evicted about 5 GiB of shards 1-6 and a repeated text prefilled 3-8 % faster than a new one [推断: PLE rows
# read from disk]. Here, once the server is up, the files it no longer reads (IQ GGUF, draft, NVFP4 shards 7-11) are dropped
# from the page cache (posix_fadvise DONTNEED, no root), the PLE / embedding ranges read, then:
#   D  new texts p5 p6 (corpus offsets 150,000 and 450,000)      E  restart, the same step, the same texts (repeat reference)
#   F  restart without the drop / PLE read, new texts p7 p8 (offsets 220,000 and 520,000; the probe-1 state)
# usage (from $LAB): (setsid bash scratch/q4_pe_probe2.sh <package commit> <fork commit, full> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/pe_probe2"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?fork commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
CORPUS="$LAB/runs/t17/inputs/corpus.txt"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
[ -x "$F" ] || { log "missing binary"; exit 1; }
log "package $PC; F $FC"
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
E="$H18 $SD ASTRAL_Q4_REUSE=1 ASTRAL_Q4_REUSE_CK=8192 ASTRAL_Q4_TOK_CACHE=1 ASTRAL_Q4_DFEED_TAIL=1 ASTRAL_Q4_TOK_PAR=1 ASTRAL_Q4_REUSE_TAIL=2 ASTRAL_Q4_GPU_SAMPLE=1 ASTRAL_Q4_SPEC_SAMPLE=1"
res() { fincore -b -n -o RES,SIZE,FILE "$M"/model-0000[1-6]-of-00011.safetensors | awk '{r+=$1; s+=$2} END {printf "shards 1-6 resident %.1f of %.1f GiB", r/2^30, s/2^30}'; }
plewarm() { python3 -IB - "$M" <<'PY'
import glob, json, os, struct, sys, time
t0, n = time.monotonic(), 0
for f in sorted(glob.glob(os.path.join(sys.argv[1], "model-*.safetensors"))):
    with open(f, "rb") as h:
        hl = struct.unpack("<Q", h.read(8))[0]; hd = json.loads(h.read(hl))
        for k, v in hd.items():
            if k != "__metadata__" and ("ple" in k or "embed_tokens" in k):
                a, b = v["data_offsets"]; h.seek(8 + hl + a); left = b - a
                while left > 0:
                    left -= len(h.read(min(left, 64 << 20)))
                n += b - a
print("read %.2f GiB in %.1f s" % (n / 2**30, time.monotonic() - t0))
PY
}
req() {  # tag, offset
  python3 -IB - "$CORPUS" "$2" "$1" "$Q/req.jsonl" <<'PY'
import json, sys, time, urllib.request
c, off, tag, out = open(sys.argv[1], encoding="utf-8").read(), int(sys.argv[2]), sys.argv[3], sys.argv[4]
body = {"model": "qwen4", "messages": [{"role": "user", "content": c[off:off + 70000] + "\n\nSummarise the text above in one sentence."}],
        "max_tokens": 1, "temperature": 0, "reasoning_effort": "off"}
t0 = time.monotonic()
r = json.load(urllib.request.urlopen(urllib.request.Request("http://localhost:8794/v1/chat/completions", data=json.dumps(body).encode(),
                                                           headers={"Content-Type": "application/json"}), timeout=600))
ms = (time.monotonic() - t0) * 1e3
open(out, "a").write(json.dumps({"tag": tag, "offset": off, "ms": ms, "usage": r.get("usage")}) + "\n")
print("%s %.0f ms %s" % (tag, ms, (r.get("usage") or {}).get("prompt_tokens")))
PY
}
drop() { python3 -IB - "$IQ" "$D"/*.safetensors "$M"/model-0000[7-9]-of-00011.safetensors "$M"/model-0001[01]-of-00011.safetensors <<'PY'
import os, sys
for f in sys.argv[1:]:
    fd = os.open(f, os.O_RDONLY); os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED); os.close(fd)
print("dropped %d files" % (len(sys.argv) - 1))
PY
}
arm() {
  local a=$1 SP up used
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$a: GPU busy ($used MiB used)"; return; }
  log "$a before start: $(res)"
  env $E ASTRAL_REQUEST_LOG="$Q/reqlog_$a.jsonl" "$F" serve-qwen4 "$M" --draft "$D" --ctx 206848 --tmax 4096 --port 8794 > "$Q/serve_$a.log" 2>&1 &
  SP=$!
  up=1; for _ in $(seq 1 300); do curl -sf localhost:8794/health > /dev/null && { up=0; break; }; kill -0 $SP 2>/dev/null || break; sleep 2; done
  if [ $up = 0 ]; then
    log "$a up: $(res); $(free -m | awk '/Mem:/ {print "free " $4 " MiB, cache " $6 " MiB"}')"
    if [ "$4" = prep ]; then log "$a $(drop); $(plewarm); $(res); $(free -m | awk '/Mem:/ {print "free " $4 " MiB"}')"; fi
    log "$a server RSS $(ps -o rss= -p $SP | awk '{printf "%.1f GiB", $1/2^20}')"
    log "$a $(req "$a-p1" $2)"
    log "$a $(req "$a-p2" $3)"
    log "$a after: $(res)"
  else log "$a: server did not come up: $(tail -2 "$Q/serve_$a.log" | tr '\n' ' ')"; fi
  kill $SP 2>/dev/null; wait $SP 2>/dev/null
  g "$a"
}
g before
log "initial: $(res)"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" "$D"/*.safetensors > /dev/null; log "gate warm: $(( $(date +%s) - t0 )) s; $(res)"
arm D 150000 450000 prep
arm E 150000 450000 prep
arm F 220000 520000 none
g after
python3 -IB - "$Q" > "$Q/summary.txt" 2>&1 <<'PY'
import json, os, sys
q = sys.argv[1]
for a in "DEF":
    try: ends = [json.loads(l)["data"] for l in open(os.path.join(q, "reqlog_%s.jsonl" % a)) if '"request_end"' in l]
    except OSError: ends = []
    print(a, [(d.get("prompt_tokens"), round(d.get("prefill_ms") or 0)) for d in ends])
PY
log "summary: $(tr '\n' '|' < "$Q/summary.txt")"
log "PE2_DONE"
