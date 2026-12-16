"""pi acceptance (v3.0.453): a second lab pi agent dir, ~/pi/agent-pa-s, equal to agent-pa (pa_fixtures.py) plus the release's
thinking-mode sampling (generation_config.json and the model card: temperature 1.0, top_p 0.95, top_k 20) as pi samplingParams,
and its wrapper ~/pi/bin/pi-pa-s. pi sends no sampling fields by default, which the server decodes greedily.
usage: python3 -IB pa_pi_sampled.py"""
import json, os, shutil

H = os.path.expanduser("~/pi")
A, S = H + "/agent-pa", H + "/agent-pa-s"
if os.path.exists(S):
    shutil.rmtree(S)
shutil.copytree(A, S)
m = json.load(open(S + "/models.json"))
for p in m["providers"].values():
    for mo in p["models"]:
        mo["samplingParams"] = {"temperature": 1.0, "top_p": 0.95, "top_k": 20}
json.dump(m, open(S + "/models.json", "w"), indent=2)
w = H + "/bin/pi-pa-s"
open(w, "w").write('#!/bin/sh\n# pi 1.10.0 against the lab server with the release sampling (pi acceptance, v3.0.453)\n'
                   'export PATH="$HOME/pi/node/bin:$PATH" PI_CODING_AGENT_DIR="$HOME/pi/agent-pa-s" PI_OFFLINE=1\n'
                   'exec "$HOME/pi/agent-pkg/node_modules/.bin/pi" "$@"\n')
os.chmod(w, 0o755)
print("pi-pa-s", json.dumps(m["providers"]["qwen4-lab"]["models"][0]["samplingParams"]))
