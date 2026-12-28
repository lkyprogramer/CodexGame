#!/usr/bin/env python3
"""Capture gateway between nginx and an inference engine (v3.0.481). Python 3.11 standard library only.

  capture_gw.py serve --listen 18343 --upstream 18345 --dir ~/capture --identity ~/qwen4-prod/IDENTITY.json
  capture_gw.py stat  --dir ~/capture          counts per day, model and client; no content
  capture_gw.py check --dir ~/capture [-n 20]  restores requests and compares them with the hash taken on the wire

serve forwards bytes unchanged in both directions, one request per connection; only the request's Connection header is set to
close. A copy of each generation request goes to a bounded queue once the reply has ended, so no capture error can reach a request.

Files under --dir (mode 0700):
  requests-YYYYMMDD.jsonl  one record per request; list elements (messages, input, tools) and instructions are {"$ref": sha256}
  blobs-YYYYMM.jsonl       {"h": sha256, "v": value}: the referenced values, each stored once
  tasks.jsonl              task labels, POST /v1/capture/tasks (task.py)
  status.json              written, dropped, errors, paused
Requests files of earlier days are compressed with zstd when that binary exists. The JSONL files are the only source of truth.
"""
import argparse
import asyncio
import collections
import glob
import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid

GENERATE = re.compile(r"^/(v1/)?(chat/completions|responses|completions|messages)$")
SPLIT = ("messages", "input", "tools")
HEADERS = ("user-agent", "x-openai-subagent", "x-astral-priority", "session_id", "session-id", "x-session-id", "conversation_id", "originator", "x-capture-task")
QUEUE_BYTES, KEEP_BYTES = 256 << 20, 64 << 20


def canon(v):
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"), sort_keys=False).encode("utf-8", "surrogatepass")


def sha(b):
    return hashlib.sha256(b).hexdigest()


def header_map(head):
    out = {}
    for line in head.split(b"\r\n")[1:]:
        k, sep, v = line.partition(b":")
        if sep:
            out[k.strip().lower().decode("latin1")] = v.strip().decode("latin1")
    return out


def dechunk(b):
    out, i = [], 0
    while True:
        j = b.find(b"\r\n", i)
        if j < 0:
            return b"".join(out)
        n = int(b[i:j].split(b";")[0] or b"0", 16)
        if n == 0:
            return b"".join(out)
        out.append(b[j + 2 : j + 2 + n])
        i = j + 2 + n + 2


def assemble(body):
    """The reply of an event stream: (reply, offsets of the first event of each kind). Covers chat completions and Responses."""
    text, think, tools, first, reply = [], [], {}, {}, {}
    done, pos = False, 0
    for line in body.split(b"\n"):
        at, pos = pos, pos + len(line) + 1
        if not line.startswith(b"data:"):
            continue
        data = line[5:].strip()
        if data == b"[DONE]":
            done = True
            continue
        x = json.loads(data)
        kind = x.get("type") or ""
        if kind.startswith("response."):
            if kind.endswith(".delta"):
                first.setdefault("reasoning" if "reasoning" in kind else "tool" if "arguments" in kind or "input" in kind else "text", at)
            if kind in ("response.completed", "response.incomplete", "response.failed"):
                reply = {k: v for k, v in x["response"].items() if k not in ("instructions", "tools")}
                done = True
            continue
        for k in ("id", "model", "usage", "timings", "error"):
            if x.get(k) is not None:
                reply[k] = x[k]
        for c in x.get("choices") or []:
            d = c.get("delta") or {}
            r = d.get("reasoning_content") or d.get("reasoning")
            if r:
                first.setdefault("reasoning", at)
                think.append(r)
            if d.get("content"):
                first.setdefault("text", at)
                text.append(d["content"])
            for tc in d.get("tool_calls") or []:
                first.setdefault("tool", at)
                t = tools.setdefault(tc.get("index", 0), {"id": None, "name": "", "arguments": ""})
                f = tc.get("function") or {}
                t["id"] = tc.get("id") or t["id"]
                t["name"] += f.get("name") or ""
                t["arguments"] += f.get("arguments") or ""
            if c.get("finish_reason"):
                reply["finish_reason"] = c["finish_reason"]
    if "output" not in reply:
        reply.update(content="".join(text), reasoning="".join(think), tool_calls=[tools[i] for i in sorted(tools)])
    reply["complete"] = done
    return reply, first


class Store:
    """The writer. Runs on its own thread; every failure is counted and kept away from the gateway."""

    def __init__(self, root, identity, quota_gb, min_free_gb):
        self.root, self.identity_path = root, identity
        self.quota, self.min_free = quota_gb * 1e9, min_free_gb * 1e9
        self.q, self.pending, self.lock = queue.Queue(), 0, threading.Lock()
        self.stat = {"written": 0, "dropped": 0, "errors": 0, "last_error": None, "paused": None, "since": time.time()}
        self.blobs, self.sessions, self.checked, self.ready = set(), collections.OrderedDict(), 0.0, False
        self.identity = {}
        threading.Thread(target=self.run, daemon=True).start()

    def put(self, job):
        size = len(job.get("body") or b"") + len(job.get("reply") or b"")
        with self.lock:
            if self.pending + size > QUEUE_BYTES:
                self.stat["dropped"] += 1
                return
            self.pending += size
        self.q.put((size, job))

    def open(self):
        os.makedirs(self.root, mode=0o700, exist_ok=True)
        os.umask(0o077)
        try:
            full = json.load(open(self.identity_path))
            self.identity = {k: full.get(k) for k in ("source", "fork", "binary_sha256", "run_sha256", "model_sha256", "engine")}
        except (OSError, ValueError, TypeError):
            self.identity = {}
        for p in glob.glob(self.root + "/blobs-*.jsonl"):
            with open(p, "rb") as f:
                for line in f:
                    if line.startswith(b'{"h":"') and line.endswith(b"\n"):
                        self.blobs.add(bytes.fromhex(line[6:70].decode()))
        for p in sorted(glob.glob(self.root + "/requests-*.jsonl"))[-2:]:
            with open(p, "rb") as f:
                for line in f:
                    try:
                        r = json.loads(line)
                        self.remember(r["chain"], r["session"])
                    except (ValueError, KeyError):
                        pass
        self.ready = True

    def remember(self, chain, session):
        self.sessions[chain] = session
        self.sessions.move_to_end(chain)
        while len(self.sessions) > 50000:
            self.sessions.popitem(last=False)

    def run(self):
        while True:
            size, job = self.q.get()
            try:
                if not self.ready:
                    self.open()
                self.space()
                if self.stat["paused"]:
                    self.stat["dropped"] += 1
                elif "task" in job:
                    self.append("tasks.jsonl", canon(job["task"]))
                else:
                    self.write(job)
                    self.stat["written"] += 1
            except Exception as e:  # noqa: BLE001 - the capture must never stop the gateway
                self.stat["errors"] += 1
                self.stat["last_error"] = "%s: %s" % (type(e).__name__, str(e)[:200])
            with self.lock:
                self.pending -= size
            try:
                with open(self.root + "/status.json.tmp", "w") as f:
                    json.dump(self.stat, f)
                os.replace(self.root + "/status.json.tmp", self.root + "/status.json")
            except OSError:
                pass

    def space(self):
        if time.time() - self.checked < 60:
            return
        self.checked = time.time()
        used = sum(e.stat().st_size for e in os.scandir(self.root) if e.is_file())
        free = shutil.disk_usage(self.root).free
        self.stat["paused"] = "quota" if used > self.quota else "disk" if free < self.min_free else None
        if self.stat["paused"]:
            print("capture paused: %s" % self.stat["paused"], file=sys.stderr, flush=True)
        today = time.strftime("requests-%Y%m%d.jsonl")
        for p in glob.glob(self.root + "/requests-*.jsonl"):
            if os.path.basename(p) < today and time.time() - os.path.getmtime(p) > 86400 and shutil.which("zstd"):
                subprocess.run(["nice", "zstd", "-q", "-10", "--rm", p], check=False)

    def append(self, name, data):
        with open(os.path.join(self.root, name), "ab") as f:
            f.write(data + b"\n")

    def ref(self, v):
        b = canon(v)
        h = sha(b)
        raw = bytes.fromhex(h)
        if raw not in self.blobs:
            self.append(time.strftime("blobs-%Y%m.jsonl"), b'{"h":"' + h.encode() + b'","v":' + b + b"}")
            self.blobs.add(raw)
        return {"$ref": h}

    def write(self, job):
        raw, t0 = job["body"], job["t0"]
        rec = {"v": 1, "id": job["id"], "ts": t0, "time": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(t0)), "path": job["path"],
               "headers": job["headers"], "engine": self.identity, "body_sha256": sha(raw), "body_bytes": len(raw)}
        links = []
        try:
            req = json.loads(raw)
            rec["exact"] = canon(req) == raw
            for k in SPLIT:
                if isinstance(req.get(k), list):
                    req[k] = [self.ref(x) for x in req[k]]
            if isinstance(req.get("instructions"), str):
                req["instructions"] = self.ref(req["instructions"])
            links = [x["$ref"] for k in ("messages", "input") if isinstance(req.get(k), list) for x in req[k]]
            rec["request"] = req
        except (ValueError, AttributeError):
            rec["request_raw"] = raw.decode("latin1")
        self.session(rec, links)
        head, _, body = job["reply"].partition(b"\r\n\r\n")
        rh = header_map(head)
        m = re.match(rb"HTTP/1\.\d (\d+)", head)
        rec["status"] = int(m[1]) if m else None
        if "chunked" in rh.get("transfer-encoding", "").lower():
            body, plain = dechunk(body), False
        else:
            plain = True
        rec["reply_sha256"], rec["reply_bytes"] = sha(body), len(body)
        times = {"end": job["end"] - t0}
        marks = job["marks"]
        if marks:
            times["first_byte"] = marks[0][0] - t0
        try:
            if rh.get("content-type", "").startswith("text/event-stream"):
                reply, first = assemble(body)
                for k, at in first.items():
                    # With chunked framing the offsets are those of the payload, a little early: good to one write.
                    want = at + (len(head) + 4 if plain else 0)
                    times["first_" + k] = next((t for t, n in marks if n > want), job["end"]) - t0
                rec["reply"] = reply
            else:
                rec["reply"] = json.loads(body) if body else None
                if isinstance(rec["reply"], dict):
                    for k in ("instructions", "tools"):
                        rec["reply"].pop(k, None)
        except (ValueError, KeyError, AttributeError, TypeError):
            rec["reply_raw"] = body.decode("latin1")
        rec["times"] = {k: round(v, 6) for k, v in times.items()}
        rec["client_left"] = job["left"]
        rec["truncated"] = job["cut"]
        self.append(time.strftime("requests-%Y%m%d.jsonl", time.localtime(t0)), canon(rec))

    def session(self, rec, links):
        """Names the session: the client's own id if it sends one, else that of the longest earlier request this one extends."""
        h, chain = "", []
        for x in links:
            h = sha((h + x).encode())[:32]
            chain.append(h)
        rec["chain"] = h or rec["id"]
        hd = rec["headers"]
        own = next((hd[k] for k in HEADERS if "session" in k or "conversation" in k if k in hd), None)
        req = rec.get("request") or {}
        own = own or req.get("prompt_cache_key") or (req.get("metadata") or {}).get("session_id")
        found = next((self.sessions[c] for c in reversed(chain) if c in self.sessions), None)
        rec["session"] = str(own) if own else found or rec["id"]
        self.remember(rec["chain"], rec["session"])


async def reply_json(w, status, v):
    b = canon(v)
    w.write(b"HTTP/1.1 %d OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % (status, len(b)) + b)
    await w.drain()


class Gateway:
    def __init__(self, store, port):
        self.store, self.port = store, port

    async def handle(self, cr, cw):
        uw = None
        try:
            head = await cr.readuntil(b"\r\n\r\n")
            t0, p0 = time.time(), time.monotonic()
            parts = head.split(b"\r\n", 1)[0].decode("latin1").split()
            method, path = parts[0], parts[1].split("?")[0]
            hd = header_map(head)
            size = int(hd.get("content-length") or 0)
            if path.startswith("/v1/capture/"):
                return await self.own(cr, cw, method, path, size)
            ur, uw = await asyncio.open_connection("127.0.0.1", self.port, limit=1 << 20)
            lines = [x for x in head[:-4].split(b"\r\n") if not x.lower().startswith((b"connection:", b"keep-alive:"))]
            payload = None
            if method == "POST" and GENERATE.match(path):
                import hashlib
                assert path == "/v1/chat/completions" and size > 0
                raw = await cr.readexactly(size)
                assert raw.startswith(b"{") and "seed" not in json.loads(raw)
                with open(os.environ["PAIR_TRIAL"]) as f:
                    trial = f.read().strip()
                if trial != getattr(self, "trial", None):
                    self.trial = trial
                    self.ordinal = 0
                self.ordinal += 1
                key = f"tb1-abba-v1 {trial} {self.ordinal}".encode()
                seed = int.from_bytes(hashlib.sha256(key).digest()[:8], "big")
                payload = b'{"seed":' + str(seed).encode() + b',' + raw[1:]
                lines = [line for line in lines if not line.lower().startswith(b"content-length:")]
                lines.append(b"Content-Length: " + str(len(payload)).encode())
            uw.write(b"\r\n".join(lines) + b"\r\nConnection: close\r\n\r\n")
            if payload is not None:
                uw.write(payload)
                await uw.drain()
            keep = method == "POST" and bool(GENERATE.match(path))
            body, left = ([], size) if payload is None else ([payload], 0)
            while left:
                b = await cr.read(min(left, 1 << 18))
                if not b:
                    return
                left -= len(b)
                uw.write(b)
                await uw.drain()
                if keep:
                    body.append(b)
            state = {"left": False, "cut": False}
            got, marks, total = [], [], 0
            watch = asyncio.create_task(self.watch(cr, uw))
            try:
                while True:
                    b = await ur.read(1 << 16)
                    if not b:
                        break
                    if keep:
                        total += len(b)
                        if total <= KEEP_BYTES:
                            got.append(b)
                            marks.append((t0 + time.monotonic() - p0, total))
                        else:
                            state["cut"] = True
                    cw.write(b)
                    await cw.drain()
            except (ConnectionError, OSError):
                state["left"] = True
            finally:
                watch.cancel()
            if keep:
                self.store.put({"id": str(uuid.uuid4()), "t0": t0, "end": t0 + time.monotonic() - p0, "path": path, "headers": {k: hd[k][:200] for k in HEADERS if k in hd},
                                "body": b"".join(body), "reply": b"".join(got), "marks": marks, **state})
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, ConnectionError, OSError, ValueError, IndexError):
            pass
        finally:
            for w in (uw, cw):
                if w is not None:
                    w.close()

    @staticmethod
    async def watch(cr, uw):
        """Passes on what the client still sends, and its FIN, so the engine sees a disconnect as it would without the gateway."""
        try:
            while b := await cr.read(1 << 16):
                uw.write(b)
            uw.write_eof()
        except (ConnectionError, OSError):
            uw.close()

    async def own(self, cr, cw, method, path, size):
        if method == "GET" and path == "/v1/capture/status":
            return await reply_json(cw, 200, self.store.stat)
        if method == "POST" and path == "/v1/capture/tasks" and 0 < size <= 4 << 20:
            try:
                task = json.loads(await cr.readexactly(size))
                assert isinstance(task, dict)
            except (ValueError, AssertionError):
                return await reply_json(cw, 400, {"error": "a JSON object is expected"})
            self.store.put({"task": {"received": time.time(), **task}})
            return await reply_json(cw, 200, {"ok": True})
        await reply_json(cw, 404, {"error": "not found"})


def lines_of(root, pattern):
    for p in sorted(glob.glob(os.path.join(root, pattern)) + glob.glob(os.path.join(root, pattern + ".zst"))):
        if p.endswith(".zst"):
            yield from subprocess.run(["zstd", "-dcq", p], capture_output=True, check=True).stdout.splitlines()
        else:
            with open(p, "rb") as f:
                yield from f


def records(root):
    return (json.loads(x) for x in lines_of(root, "requests-*.jsonl"))


def load_blobs(root):
    return {x["h"]: x["v"] for x in map(json.loads, lines_of(root, "blobs-*.jsonl"))}


def restore(rec, blobs):
    req = dict(rec["request"])
    for k in SPLIT:
        if isinstance(req.get(k), list):
            req[k] = [blobs[x["$ref"]] for x in req[k]]
    if isinstance(req.get("instructions"), dict):
        req["instructions"] = blobs[req["instructions"]["$ref"]]
    return req


def stat(root):
    n = collections.Counter()
    for r in records(root):
        n[(r["time"][:10], (r.get("request") or {}).get("model"), r["headers"].get("user-agent", "")[:24], r["status"])] += 1
    for k, v in sorted(n.items(), key=str):
        print(v, *k)


def check(root, last):
    blobs, rows = load_blobs(root), list(records(root))[-last:]
    same = exact = 0
    for r in rows:
        if "request" in r:
            b = canon(restore(r, blobs))
            exact += r["exact"]
            same += (sha(b) == r["body_sha256"]) == r["exact"]
    print("records %d, restored byte for byte %d, consistent %d, sessions %d" % (len(rows), exact, same, len({r["session"] for r in rows})))
    return 0 if same == len(rows) else 1


async def follow(pid):
    """Exits with the engine, whose pid the starting script passes (it becomes the engine by exec)."""
    while os.path.isdir("/proc/%d" % pid):
        await asyncio.sleep(1)
    os._exit(0)


async def serve(a):
    store = Store(os.path.expanduser(a.dir), os.path.expanduser(a.identity), a.quota_gb, a.min_free_gb)
    server = await asyncio.start_server(Gateway(store, a.upstream).handle, "127.0.0.1", a.listen, limit=1 << 20, backlog=256)
    print("capture gateway 127.0.0.1:%d -> %d" % (a.listen, a.upstream), file=sys.stderr, flush=True)
    if a.engine_pid:
        server.follower = asyncio.create_task(follow(a.engine_pid))
    async with server:
        await server.serve_forever()


def main():
    p = argparse.ArgumentParser()
    s = p.add_subparsers(dest="cmd", required=True)
    v = s.add_parser("serve")
    v.add_argument("--listen", type=int, required=True)
    v.add_argument("--upstream", type=int, required=True)
    v.add_argument("--identity", default="")
    v.add_argument("--engine-pid", type=int, default=0)
    v.add_argument("--quota-gb", type=float, default=30)
    v.add_argument("--min-free-gb", type=float, default=40)
    c = s.add_parser("check")
    c.add_argument("-n", type=int, default=20)
    for x in (v, c, s.add_parser("stat")):
        x.add_argument("--dir", default="~/capture")
    a = p.parse_args()
    if a.cmd == "serve":
        asyncio.run(serve(a))
    elif a.cmd == "stat":
        stat(os.path.expanduser(a.dir))
    else:
        sys.exit(check(os.path.expanduser(a.dir), a.n))


if __name__ == "__main__":
    main()
