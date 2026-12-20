#!/usr/bin/env bash
# v3.0.484 part 3: one smoke task per arm, then the final chain. The template renders xhigh as "Reasoning strength: 512" (high: 256).
set -u; O=$HOME/inkling-lab-v3/runs/q4/gl_g4; source "$HOME/inkling-lab-v3/scratch/gl/gl_lib.sh"; G=$HOME/glimmer/g3
grep -q '^xhigh.*Reasoning strength: 512' "$O/template.txt" || { log "STOP: the template does not show strength 512"; exit 1; }
S=$G/smoke_x; rm -rf $S; cd $G
for a in glimmer qwen; do bash bin/block.sh $a $S t01-rg-columns.xhigh.r1 || { log "STOP: smoke $a rc $?"; exit 1; }; cd $G; done
python3 - "$S" <<'E' || { log "STOP: smoke results"; exit 1; }
import json,sys
r=[json.loads(l) for l in open(sys.argv[1]+"/runs.jsonl")]; g=[json.loads(l) for l in open(sys.argv[1]+"/grades.jsonl")]
print([(x["arm"],x["rc"],x["wall"]) for x in r],[(x["arm"],x["ok"]) for x in g]); sys.exit(0 if len(r)==2 and all(x["rc"]==0 for x in r) and all(x["ok"] is not None for x in g) else 1)
E
log "smoke fine, chain starts"; sha256sum $GB scratch/gl/gl_lib.sh 2>/dev/null; exec bash chain4.sh
