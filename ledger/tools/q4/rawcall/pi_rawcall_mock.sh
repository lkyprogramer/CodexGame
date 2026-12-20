#!/usr/bin/env bash
# v3.0.485: pi 1.10.0 against a mock OpenAI server that answers the first request with one tool call whose arguments are the raw
# Qwen4 markup (not JSON; an undeclared key cwd), as the fixed engine sends a call that does not parse. The second request must
# carry pi's tool result "Invalid arguments for tool ..." (the call did not run); the mock then answers SAW_ERROR.
# usage (on the 4090, no GPU): bash pi_rawcall_mock.sh
set -u
T=$(mktemp -d); mkdir -p $T/agent $T/work
cat > $T/mock.py <<'EOF'

import json, sys, http.server, threading
RAW = "\n<function=bash>\n<parameter=command>\necho hi\n</parameter>\n<parameter=cwd>\n/tmp\n</parameter>\n</function>\n"
log = open(sys.argv[2], "a")
class H(http.server.BaseHTTPRequestHandler):
    n = 0
    def log_message(self, *a): pass
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        H.n += 1
        msgs = body["messages"]
        tools = [m for m in msgs if m.get("role") == "tool"]
        asst = [m for m in msgs if m.get("role") == "assistant"]
        log.write(json.dumps({"req": H.n, "tool_msgs": [str(m.get("content"))[:400] for m in tools],
                              "assistant_args": [tc["function"]["arguments"] for m in asst for tc in (m.get("tool_calls") or [])]}) + "\n"); log.flush()
        self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
        def ev(o): self.wfile.write(("data: " + json.dumps(o) + "\n\n").encode()); self.wfile.flush()
        base = {"id": "c%d" % H.n, "object": "chat.completion.chunk", "created": 0, "model": "m"}
        if H.n == 1:
            ev(dict(base, choices=[{"index": 0, "delta": {"content": "Let me run it."}, "finish_reason": None}]))
            ev(dict(base, choices=[{"index": 0, "delta": {"tool_calls": [{"index": 0, "id": "call_x_0", "type": "function", "function": {"name": "bash", "arguments": RAW}}]}, "finish_reason": "tool_calls"}]))
        else:
            saw = any("Invalid arguments" in str(m.get("content")) for m in tools)
            ev(dict(base, choices=[{"index": 0, "delta": {"content": "SAW_ERROR" if saw else "NO_ERROR"}, "finish_reason": "stop"}]))
        ev(dict(base, choices=[], usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}))
        self.wfile.write(b"data: [DONE]\n\n"); self.wfile.flush()
http.server.ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()

EOF
echo '{"providers":{"mock":{"baseUrl":"http://127.0.0.1:18399/v1","api":"openai-completions","apiKey":"x","compat":{"supportsStore":false},"models":[{"id":"m","name":"m","reasoning":false,"input":["text"],"contextWindow":128000,"maxTokens":4096}]}}}' > $T/agent/models.json; echo '{"defaultProvider":"mock","defaultModel":"m"}' > $T/agent/settings.json
python3 -I $T/mock.py 18399 $T/log.jsonl & MP=$!
sleep 1
cd $T/work && PATH="$HOME/pi/node/bin:$PATH" PI_CODING_AGENT_DIR=$T/agent PI_OFFLINE=1 timeout 120 $HOME/pi/agent-pkg/node_modules/.bin/pi -p --no-session "Say hi using bash." > $T/out.txt 2>&1; echo "pi_rc=$?"
kill $MP
echo "--- pi output"; cat $T/out.txt; echo "--- mock log"; cat $T/log.jsonl
rm -rf $T
