"""v3.0.456 R0: what Codex sends to a Responses provider, without the model or the GPU. A local endpoint on 127.0.0.1:PORT serves
the catalog at GET /v1/codex/models and answers each POST /v1/responses with one short assistant message; it records each request's
shape (field names and kinds, tool types and names, input item types and roles, sizes; never headers or text) to OUT (JSONL).
Then runs: CODEX_HOME=... codex exec ... "reply ok" (the codex command line is given after --).
usage: python3 -IB codex_capture.py CATALOG_JSON OUT_JSONL PORT -- codex exec ..."""
import http.server, json, os, subprocess, sys, threading

cat_path, out, port = sys.argv[1], sys.argv[2], int(sys.argv[3])
cmd = sys.argv[sys.argv.index("--") + 1:]
catalog = open(cat_path, "rb").read()
rec = open(out, "w")
lock = threading.Lock()


def kind(v):
    return type(v).__name__


def shape(body):
    tools = []
    for t in body.get("tools") or []:
        e = {"type": t.get("type"), "name": t.get("name"), "keys": sorted(t)}
        if t.get("type") == "namespace":
            e["members"] = [(m.get("type"), m.get("name")) for m in t.get("tools") or []]
        tools.append(e)
    items = []
    for it in body.get("input") or []:
        e = {"type": it.get("type"), "role": it.get("role"), "keys": sorted(it)}
        if isinstance(it.get("content"), list):
            e["parts"] = [p.get("type") for p in it["content"]]
        items.append(e)
    return {
        "fields": {k: kind(v) for k, v in body.items()},
        "values": {k: body.get(k) for k in ("model", "store", "stream", "tool_choice", "parallel_tool_calls", "reasoning", "include", "text", "service_tier", "truncation", "max_output_tokens", "temperature", "top_p")},
        "tools": tools,
        "input": items,
        "bytes": len(json.dumps(body)),
    }


class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_GET(self):
        with lock:
            rec.write(json.dumps({"get": self.path.split("?")[0], "query_keys": sorted(q.split("=")[0] for q in self.path.partition("?")[2].split("&") if q)}) + "\n"); rec.flush()
        if self.path.split("?")[0] == "/v1/codex/models":
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(catalog))); self.end_headers(); self.wfile.write(catalog)
        else:
            self.send_response(404); self.send_header("Content-Length", "0"); self.end_headers()

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        with lock:
            rec.write(json.dumps({"post": self.path, "chunked": "chunked" in (self.headers.get("Transfer-Encoding") or ""), "shape": shape(body)}) + "\n"); rec.flush()
        msg = {"type": "message", "id": "msg_cap", "role": "assistant", "status": "completed", "content": [{"type": "output_text", "text": "ok", "annotations": []}]}
        ev = [("response.created", {"response": {"id": "resp_cap", "status": "in_progress", "output": []}}),
              ("response.output_item.added", {"output_index": 0, "item": dict(msg, status="in_progress", content=[])}),
              ("response.output_text.delta", {"output_index": 0, "content_index": 0, "item_id": "msg_cap", "delta": "ok"}),
              ("response.output_item.done", {"output_index": 0, "item": msg}),
              ("response.completed", {"response": {"id": "resp_cap", "status": "completed", "output": [msg], "usage": {"input_tokens": 10, "output_tokens": 1, "total_tokens": 11, "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}}}})]
        b = "".join("event: %s\ndata: %s\n\n" % (k, json.dumps(dict(v, type=k, sequence_number=i))) for i, (k, v) in enumerate(ev)).encode()
        self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.send_header("Content-Length", str(len(b))); self.send_header("Connection", "close"); self.end_headers(); self.wfile.write(b)
        self.close_connection = True


srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
try:
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    print("codex rc %d, last output line: %s" % (r.returncode, (r.stdout.strip().splitlines() or [""])[-1][:80]))
    if r.returncode:
        print("stderr tail: " + r.stderr.strip()[-600:])
finally:
    srv.shutdown()
    rec.close()
