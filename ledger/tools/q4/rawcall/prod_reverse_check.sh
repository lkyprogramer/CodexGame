#!/usr/bin/env bash
# v3.0.485: after the deploy, the gate's x1_2 question (reverse the nonce) five times through nginx 28343 at xhigh, chat completions.
# The key is read from the nginx map into a variable and given to curl as a header file; it is never printed or written.
set -u
K=$(python3 -IB -c 'import re; print(re.findall(r"\"Bearer ([^\"]*)\"\s+1\s*;", open("/etc/nginx/conf.d/openclaw-28343.conf").read())[0])')
AH() { printf 'Authorization: Bearer %s' "$K"; }
T=$(mktemp -d)
printf '%s' '{"model":"openclaw/Qwen4-35B-A3B","stream":false,"reasoning_effort":"xhigh","messages":[{"role":"user","content":"Reverse this string character by character: df815a2b014ef04cf864690f. Reply with the reversed string only."}]}' > $T/req.json
for i in 1 2 3 4 5; do curl -s -H @<(AH) -H 'Content-Type: application/json' --data-binary @$T/req.json http://127.0.0.1:28343/v1/chat/completions > $T/r$i.json; python3 -IB -c 'import json,sys; a=json.load(open(sys.argv[1]))["choices"][0]["message"]["content"].strip(); print(sys.argv[2], a, a=="f096468fc40fe410b2a518fd")' $T/r$i.json $i; done
rm -rf $T
