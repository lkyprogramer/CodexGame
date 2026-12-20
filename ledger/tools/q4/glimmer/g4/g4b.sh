#!/usr/bin/env bash
# v3.0.484 part 2: Meta's engine with its draft (the first try ran out of memory), the xhigh template check, one smoke task per arm, then the final chain.
set -u; O=$HOME/inkling-lab-v3/runs/q4/gl_g4; source "$HOME/inkling-lab-v3/scratch/gl/gl_lib.sh"; J=$O/speed2.jsonl; SP="python3 -IB $HOME/glimmer/g3/bin/speed.py"; G=$HOME/glimmer/g3
trap 'kill $(cat "$O/server.pid" 2>/dev/null) 2>/dev/null; prod_start; guard; log PART2_STOP' EXIT
guard; prod_stop; for _ in $(seq 60); do [ "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)" -lt 1500 ] && break; sleep 1; done
export HF_HOME=$HOME/glimmer/mi/hf HF_HUB_OFFLINE=1
meta() { local n=$1 i; shift; rm -f "$O/models_$n.json"; (cd ~/glimmer/mi; exec venv/bin/muse-inference serve --host 127.0.0.1 --port $PORT --concurrency 1 "$@") > "$O/serve_$n.txt" 2>&1 < /dev/null & GP=$!; echo $GP > "$O/server.pid"
  for i in $(seq 360); do kill -0 $GP 2>/dev/null || { log "$n exited"; return 1; }; curl -sf -m 2 http://127.0.0.1:$PORT/v1/models > "$O/models_$n.json" 2>/dev/null && break; sleep 0.5; done; [ -s "$O/models_$n.json" ] || { log "$n not up"; gl_down; return 1; }; log "$n up, $(nvidia-smi --query-gpu=memory.used --format=csv,noheader | head -1): $*"; }
mid() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["data"][0]["id"])' "$1"; }
meta meta_dfA --dflash --context 131072 --prefix-cache-entries 1 && { $SP $PORT $J meta_dfA decode --depths 0,32000 --model "$(mid "$O/models_meta_dfA.json")" >> "$O/err.txt" 2>&1; log "meta_dfA rc $?"; gl_down; }
meta meta_dfB --dflash --context 131072 --prefix-cache-entries 1 --kv-storage q4_gs32_zpf16 && { $SP $PORT $J meta_dfB decode prefill --depths 0,32000,100000 --model "$(mid "$O/models_meta_dfB.json")" >> "$O/err.txt" 2>&1; log "meta_dfB rc $?"; gl_down; }
gl_up tmpl -c 8192 -b 4096 -ub 512 && { for e in high xhigh; do curl -s -m 10 http://127.0.0.1:$PORT/apply-template -H 'Content-Type: application/json' -d '{"messages":[{"role":"user","content":"hi"}],"reasoning_effort":"'$e'"}' | python3 -c 'import json,sys; print(sys.argv[1], json.dumps(json.load(sys.stdin).get("prompt"))[:700])' $e; done > "$O/template.txt" 2>&1; gl_down; }
trap - EXIT; prod_start; guard; log PART2_DONE
grep -q '^xhigh.*xhigh' "$O/template.txt" || { log "STOP: the template does not show xhigh"; exit 1; }
S=$G/smoke_x; rm -rf $S; cd $G
for a in glimmer qwen; do bash bin/block.sh $a $S t01-rg-columns.xhigh.r1 || { log "STOP: smoke $a rc $?"; exit 1; }; cd $G; done
python3 - "$S" <<'E' || { log "STOP: smoke results"; exit 1; }
import json,sys
r=[json.loads(l) for l in open(sys.argv[1]+"/runs.jsonl")]; g=[json.loads(l) for l in open(sys.argv[1]+"/grades.jsonl")]
print([(x["arm"],x["rc"],x["wall"]) for x in r],[(x["arm"],x["ok"]) for x in g]); sys.exit(0 if len(r)==2 and all(x["rc"]==0 for x in r) and all(x["ok"] is not None for x in g) else 1)
E
log "smoke fine, chain starts"; sha256sum $GB scratch/gl/gl_lib.sh 2>/dev/null; exec bash chain4.sh
