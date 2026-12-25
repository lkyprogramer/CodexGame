#!/usr/bin/env python3
"""A caching npm registry for tasks that install packages. usage: npm_cache.py <port> <cache dir> [upstream] [--frozen]
Answers GET only. What was fetched once is served from disk from then on, so version ranges keep resolving to the same versions; with --frozen nothing else is fetched."""
import hashlib, http.server, json, os, sys, threading, urllib.error, urllib.parse, urllib.request

PORT, DIR = int(sys.argv[1]), sys.argv[2]
UP = sys.argv[3] if len(sys.argv) > 3 and not sys.argv[3].startswith("--") else "https://registry.npmmirror.com"
FROZEN = "--frozen" in sys.argv
os.makedirs(DIR, exist_ok=True)
locks, guard = {}, threading.Lock()


class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def reply(self, code, body, kind="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.reply(404, b"{}")

    def do_GET(self):
        path = urllib.parse.unquote(self.path.split("?")[0])
        tar = path.endswith(".tgz")
        f = os.path.join(DIR, hashlib.sha256(path.encode()).hexdigest() + (".tgz" if tar else ".json"))
        with guard:
            lock = locks.setdefault(f, threading.Lock())
        with lock:
            if not os.path.exists(f):
                if FROZEN:
                    return self.reply(404, b'{"error":"not in the offline registry"}')
                q = urllib.request.Request(UP + urllib.parse.quote(path, safe="/@"), headers={"Accept": "*/*" if tar else "application/vnd.npm.install-v1+json", "User-Agent": "npm-cache"})
                for i in range(4):
                    try:
                        with urllib.request.urlopen(q, timeout=60) as r:
                            b = r.read()
                        break
                    except urllib.error.HTTPError as e:
                        return self.reply(e.code, b"{}")
                    except OSError:
                        if i == 3:
                            return self.reply(502, b"{}")
                if not tar:
                    d = json.loads(b)
                    for v in (d.get("versions") or {}).values():
                        u = urllib.parse.urlparse(v["dist"]["tarball"])
                        v["dist"]["tarball"] = "http://127.0.0.1:%d%s" % (PORT, u.path)
                    b = json.dumps(d).encode()
                with open(f + ".part", "wb") as o:
                    o.write(b)
                os.replace(f + ".part", f)
        self.reply(200, open(f, "rb").read(), "application/octet-stream" if tar else "application/json")

    def log_message(self, *a):
        pass


http.server.ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
