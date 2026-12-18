import json, os, re, shutil, stat
H = os.path.expanduser("~/pi")
A = H + "/agent-dir"
PKG = H + "/agent-pkg/node_modules/@earendil-works/pi-coding-agent"
os.makedirs(H + "/bin", exist_ok=True)
w = H + "/bin/pi"
open(w, "w").write('#!/bin/sh\n# pi 1.10.0 with its own Node 22 and agent dir (Qwen4 prod test, 2026-12-13)\nexport PATH="$HOME/pi/node/bin:$PATH" PI_CODING_AGENT_DIR="$HOME/pi/agent-dir" PI_OFFLINE=1\nexec "$HOME/pi/agent-pkg/node_modules/.bin/pi" "$@"\n')
os.chmod(w, 0o755)
open(H + "/getkey.py", "w").write('import re\nprint(re.search(r\'"Bearer ([^"]+)" 1;\', open("/etc/nginx/conf.d/openclaw-28343.conf").read()).group(1))\n')
os.makedirs(A + "/extensions/subagent", exist_ok=True); os.makedirs(A + "/agents", exist_ok=True)
models = {"providers": {"qwen4-4090": {
  "baseUrl": "http://127.0.0.1:28343/v1", "api": "openai-completions",
  "apiKey": "!python3 -I " + H + "/getkey.py",
  "compat": {"supportsStore": False},
  "models": [{"id": "openclaw/Qwen4-35B-A3B", "name": "Qwen4-35B-A3B (4090)", "reasoning": True, "input": ["text"],
              "contextWindow": 204800, "maxTokens": 32768,
              "thinkingLevelMap": {"off": "off", "minimal": None, "medium": None, "xhigh": "xhigh"}}]}}}
json.dump(models, open(A + "/models.json", "w"), indent=2)
json.dump({"defaultProvider": "qwen4-4090", "defaultModel": "openclaw/Qwen4-35B-A3B", "defaultThinkingLevel": "high"}, open(A + "/settings.json", "w"), indent=2)
src = open(PKG + "/examples/extensions/subagent/index.ts").read()
src = src.replace("const MAX_CONCURRENCY = 4;", "const MAX_CONCURRENCY = 1; // one GPU, one request at a time (Qwen4 4090)")
src = src.replace('\tpi.registerTool({\n\t\tname: "subagent",', '\tpi.registerTool({\n\t\tname: "subagent",\n\t\texecutionMode: "sequential",', 1)
assert "MAX_CONCURRENCY = 1" in src and 'executionMode: "sequential"' in src
open(A + "/extensions/subagent/index.ts", "w").write(src)
shutil.copy(PKG + "/examples/extensions/subagent/agents.ts", A + "/extensions/subagent/agents.ts")
for f in os.listdir(PKG + "/examples/extensions/subagent/agents"):
    t = open(PKG + "/examples/extensions/subagent/agents/" + f).read()
    open(A + "/agents/" + f, "w").write(re.sub(r"(?m)^model: .*\n", "", t))
print(sorted(os.listdir(A)), sorted(os.listdir(A + "/agents")))
