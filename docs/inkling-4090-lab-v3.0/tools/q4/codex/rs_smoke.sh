#!/usr/bin/env bash
# v3.0.456: raw HTTP smoke of the lab server (stream and non-stream /v1/responses, catalog, a refused field).
U=http://127.0.0.1:18344/v1
O=$HOME/inkling-lab-v3/runs/q4/rs/smoke; mkdir -p "$O"
curl -s -m 120 -N $U/responses -H 'Content-Type: application/json' -d '{"model":"openclaw/Qwen4-35B-A3B","input":"What is 17*23? Answer with the number only.","stream":true,"reasoning":{"effort":"low"}}' > "$O/stream.txt"
grep -o '"type":"response\.[a-z_.]*"' "$O/stream.txt" | sort | uniq -c
grep '^data: {"type":"response.completed"' "$O/stream.txt" | sed 's/^data: //' | python3 -IB -c 'import json,sys; r=json.load(sys.stdin)["response"]; print("status", r["status"], "usage", json.dumps(r["usage"])); print("answer", [c["text"] for o in r["output"] if o["type"]=="message" for c in o["content"]])'
curl -s -m 120 $U/responses -H 'Content-Type: application/json' -d '{"model":"openclaw/Qwen4-35B-A3B","input":[{"role":"user","content":"List files"}],"tools":[{"type":"function","name":"exec_command","parameters":{"type":"object","properties":{"cmd":{"type":"string"}},"required":["cmd"]}}],"reasoning":{"effort":"low"}}' | python3 -IB -c 'import json,sys; r=json.load(sys.stdin); print("non-stream", r["status"], [(o["type"], o.get("name"), o.get("arguments")) for o in r["output"]])'
curl -s -m 10 $U/responses -H 'Content-Type: application/json' -d '{"model":"openclaw/Qwen4-35B-A3B","input":"x","previous_response_id":"resp_1"}' -w ' http %{http_code}\n'
curl -s -m 10 "$U/codex/models?client_version=0.178.0" | python3 -IB -c 'import json,sys; m=json.load(sys.stdin)["models"]; print("catalog", [x["slug"] for x in m])'
