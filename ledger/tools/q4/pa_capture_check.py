"""v3.0.455: shows which request fields pi sends with a given agent dir, without a model server or the GPU. A copy of the agent dir
(its baseUrl pointed at a local capture endpoint on 127.0.0.1:PORT) is used for one pi -p call per thinking level; the endpoint records
each request body's fields except messages and tools (never headers, so no key) and answers with a two-chunk stream. The copy is deleted.
usage: python3 -IB pa_capture_check.py AGENT_DIR LABEL [PORT]"""
import http.server, json, os, shutil, subprocess, sys, tempfile, threading

src, label = os.path.expanduser(sys.argv[1]), sys.argv[2]
port = int(sys.argv[3]) if len(sys.argv) > 3 else 18399
got = []


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        got.append({k: v for k, v in body.items() if k not in ("messages", "tools")})
        mdl = body.get("model", "m")
        ch = lambda delta, fin, extra=None: "data: " + json.dumps(dict({"id": "cap", "object": "chat.completion.chunk", "created": 0, "model": mdl, "choices": [{"index": 0, "delta": delta, "finish_reason": fin}]}, **(extra or {}))) + "\n\n"
        out = ch({"role": "assistant", "content": "ok"}, None) + ch({}, "stop", {"usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}) + "data: [DONE]\n\n"
        b = out.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)


srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
tmp = tempfile.mkdtemp(prefix="pa_cap_", dir=os.path.expanduser("~/pi/work"))
try:
    ad = tmp + "/agent"
    shutil.copytree(src, ad)
    m = json.load(open(ad + "/models.json"))
    for p in m["providers"].values():
        p["baseUrl"] = "http://127.0.0.1:%d/v1" % port
    json.dump(m, open(ad + "/models.json", "w"), indent=2)
    env = dict(os.environ, PATH=os.path.expanduser("~/pi/node/bin") + ":" + os.environ["PATH"], PI_CODING_AGENT_DIR=ad, PI_OFFLINE="1")
    pi = os.path.expanduser("~/pi/agent-pkg/node_modules/.bin/pi")
    for th in ("high", "xhigh", "off"):
        n0 = len(got)
        r = subprocess.run([pi, "-p", "-nc", "-na", "--thinking", th, "--session-dir", tmp + "/s", "reply ok"], cwd=tmp, env=env,
                           capture_output=True, text=True, timeout=120)
        for g in got[n0:]:
            print(json.dumps({"label": label, "thinking": th, "rc": r.returncode, "out": r.stdout.strip()[:40], "fields": g}, sort_keys=True))
        if len(got) == n0:
            print(json.dumps({"label": label, "thinking": th, "rc": r.returncode, "out": (r.stdout + r.stderr).strip()[-300:], "fields": None}))
finally:
    shutil.rmtree(tmp)
    srv.shutdown()
