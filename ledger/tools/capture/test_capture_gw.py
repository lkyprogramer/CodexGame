#!/usr/bin/env python3
"""Tests of capture_gw.py against a fake engine. Usage: python3 -B test_capture_gw.py"""
import http.client
import json
import os
import shutil
import socket
import socketserver
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import capture_gw as g  # noqa: E402

SEEN = {"closed": threading.Event()}


def sse(*xs):
    return b"".join(b"data: " + json.dumps(x).encode() + b"\n\n" for x in xs) + b"data: [DONE]\n\n"


CHAT = sse({"id": "chatcmpl-7", "model": "m", "choices": [{"delta": {"reasoning_content": "想"}}]}, {"choices": [{"delta": {"content": "a"}}]},
           {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "ls", "arguments": "{\"p\""}}]}}]},
           {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": ":1}"}}]}, "finish_reason": "tool_calls"}], "usage": {"total_tokens": 3}})


class Engine(socketserver.BaseRequestHandler):
    def handle(self):
        f = self.request.makefile("rb")
        head = b""
        while not head.endswith(b"\r\n\r\n"):
            b = f.readline()
            if not b:
                return
            head += b
        path, hd = head.split()[1].decode(), g.header_map(head)
        if int(hd.get("content-length") or 0) > 1 << 30:
            self.request.sendall(b"HTTP/1.1 413 Payload Too Large\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            return
        if "expect" in hd:
            self.request.sendall(b"HTTP/1.1 100 Continue\r\n\r\n")
        body = f.read(int(hd.get("content-length") or 0))
        SEEN["body"], SEEN["head"] = body, head
        mode = json.loads(body).get("mode") if body[:1] == b"{" else None
        if mode == "slow":
            self.request.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n")
            if f.read(1) == b"":
                SEEN["closed"].set()
            return
        if mode == "chunked":
            self.request.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nTransfer-Encoding: chunked\r\n\r\n")
            for i in range(0, len(CHAT), 37):
                c = CHAT[i : i + 37]
                self.request.sendall(b"%x\r\n" % len(c) + c + b"\r\n")
            self.request.sendall(b"0\r\n\r\n")
        elif mode == "stream":
            self.request.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n")
            for part in CHAT.split(b"\n\n")[:-1]:
                self.request.sendall(part + b"\n\n")
                time.sleep(0.01)
        else:
            b = json.dumps({"id": "x", "path": path}).encode()
            self.request.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % len(b) + b)


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = daemon_threads = True


def raw(port, body, path="/v1/chat/completions", head=b""):
    s = socket.create_connection(("127.0.0.1", port))
    s.sendall(b"POST %s HTTP/1.1\r\nHost: x\r\n%sContent-Length: %d\r\n\r\n" % (path.encode(), head, len(body)) + body)
    out = b""
    while b := s.recv(65536):
        out += b
    return out


class Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = Server(("127.0.0.1", 0), Engine)
        threading.Thread(target=cls.engine.serve_forever, daemon=True).start()
        cls.up = cls.engine.server_address[1]

    def gateway(self, root=None, *extra):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        root = root or tempfile.mkdtemp()
        p = subprocess.Popen([sys.executable, "-B", HERE + "/capture_gw.py", "serve", "--listen", str(port), "--upstream", str(self.up), "--dir", root, "--min-free-gb", "0", *extra], stderr=subprocess.PIPE)
        p.stderr.readline()
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stderr.close(), shutil.rmtree(root, ignore_errors=True)))
        return port, root

    def wait(self, root, n, key="written"):
        for _ in range(200):
            try:
                st = json.load(open(root + "/status.json"))
                if st[key] >= n:
                    return st
            except (OSError, ValueError):
                pass
            time.sleep(0.02)
        self.fail("status never reached %s=%d" % (key, n))

    def test_bytes_unchanged_and_record(self):
        port, root = self.gateway()
        msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "你好 \"x\"\n"}]
        bodies = [json.dumps({"model": "m", "mode": m, "messages": msgs, "t": 1.0}, ensure_ascii=a).encode() for m in ("stream", "chunked", "plain") for a in (True, False)]
        for b in bodies:
            self.assertEqual(raw(port, b), raw(self.up, b))
            self.assertEqual(SEEN["body"], b)
        self.wait(root, len(bodies))
        rows, blobs = list(g.records(root)), g.load_blobs(root)
        self.assertEqual(len(blobs), 2)
        for r, b in zip(rows, bodies):
            self.assertEqual(g.restore(r, blobs), json.loads(b))
            self.assertEqual(r["body_sha256"], g.sha(b))
        for r in rows[:4]:
            self.assertEqual((r["reply"]["reasoning"], r["reply"]["content"], r["reply"]["finish_reason"], r["reply"]["complete"]), ("想", "a", "tool_calls", True))
            self.assertEqual(r["reply"]["tool_calls"], [{"id": "c1", "name": "ls", "arguments": '{"p":1}'}])
        t = rows[0]["times"]
        self.assertTrue(0 < t["first_byte"] <= t["first_reasoning"] < t["first_text"] < t["first_tool"] <= t["end"])
        self.assertEqual(rows[4]["reply"]["path"], "/v1/chat/completions")
        self.assertEqual(g.check(root, 20), 0)

    def test_sessions(self):
        port, root = self.gateway()
        a = [{"role": "system", "content": "s"}, {"role": "user", "content": "1"}]
        b = a + [{"role": "assistant", "content": "r"}, {"role": "user", "content": "2"}]
        other = [a[0], {"role": "user", "content": "other"}]
        for m in (a, b, other):
            raw(port, json.dumps({"messages": m}).encode())
        raw(port, json.dumps({"messages": b}).encode(), head=b"session_id: mine\r\n")
        self.wait(root, 4)
        s = [r["session"] for r in g.records(root)]
        self.assertEqual(s[0], s[1])
        self.assertNotEqual(s[0], s[2])
        self.assertEqual(s[3], "mine")

    def test_responses_stream(self):
        out, first = g.assemble(b'event: x\ndata: {"type":"response.output_text.delta","delta":"a"}\n\ndata: {"type":"response.completed","response":{"id":"resp_1","instructions":"long","output":[1]}}\n\n')
        self.assertEqual((out["id"], out["output"], out["complete"], "instructions" in out, first["text"]), ("resp_1", [1], True, False, 9))

    def test_client_leaves(self):
        port, root = self.gateway()
        SEEN["closed"].clear()
        b = b'{"mode":"slow"}'
        s = socket.create_connection(("127.0.0.1", port))
        s.sendall(b"POST /v1/responses HTTP/1.1\r\nContent-Length: %d\r\n\r\n" % len(b) + b)
        s.recv(10)
        s.close()
        self.assertTrue(SEEN["closed"].wait(2))

    def test_answer_before_the_body(self):
        port, root = self.gateway()
        s = socket.create_connection(("127.0.0.1", port), timeout=5)
        s.sendall(b"POST /v1/chat/completions HTTP/1.1\r\nContent-Length: 1000000000000\r\n\r\n")
        self.assertTrue(s.recv(100).startswith(b"HTTP/1.1 413"))
        b = b'{"mode":"plain","messages":[]}'
        s = socket.create_connection(("127.0.0.1", port), timeout=5)
        s.sendall(b"POST /v1/chat/completions HTTP/1.1\r\nExpect: 100-continue\r\nContent-Length: %d\r\n\r\n" % len(b))
        self.assertTrue(s.recv(100).startswith(b"HTTP/1.1 100"))
        s.sendall(b)
        self.assertTrue(s.recv(100).startswith(b"HTTP/1.1 200"))
        self.wait(root, 1)
        self.assertEqual([r["body_sha256"] for r in g.records(root)], [g.sha(b)])

    def test_capture_failures_do_not_reach_requests(self):
        b = b'{"mode":"stream","messages":[{"role":"user","content":"x"}]}'
        want = raw(self.up, b)
        port, _ = self.gateway("/proc/nope")  # the directory cannot be made
        self.assertEqual([raw(port, b) for _ in range(3)], [want] * 3)
        port, root = self.gateway(None, "--quota-gb", "-1")  # over quota: paused
        self.assertEqual(raw(port, b), want)
        self.assertEqual(self.wait(root, 1, "dropped")["paused"], "quota")
        port, root = self.gateway()  # the directory vanishes while running
        raw(port, b)
        self.wait(root, 1)
        shutil.rmtree(root)
        self.assertEqual([raw(port, b) for _ in range(3)], [want] * 3)
        port, root = self.gateway()  # not JSON
        self.assertEqual(raw(port, b"nope"), raw(self.up, b"nope"))
        self.wait(root, 1)
        self.assertEqual(next(g.records(root))["request_raw"], "nope")

    def test_tasks_and_status(self):
        port, root = self.gateway()
        c = http.client.HTTPConnection("127.0.0.1", port)
        c.request("POST", "/v1/capture/tasks", json.dumps({"task": "t1"}))
        self.assertEqual(json.load(c.getresponse()), {"ok": True})
        c = http.client.HTTPConnection("127.0.0.1", port)
        c.request("GET", "/v1/capture/status")
        self.assertIn("dropped", json.load(c.getresponse()))
        time.sleep(0.3)
        self.assertEqual(json.loads(open(root + "/tasks.jsonl").read())["task"], "t1")

    def test_task_labels(self):
        port, root = self.gateway()
        home, repo = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.addCleanup(lambda: [shutil.rmtree(x, ignore_errors=True) for x in (home, repo)])
        env = dict(os.environ, HOME=home, CAPTURE_URL="http://127.0.0.1:1")

        def sh(*a):
            return subprocess.run(a, cwd=repo, env=env, check=True, capture_output=True, text=True).stdout

        def task(*a):
            return sh(sys.executable, "-B", HERE + "/task.py", *a)

        sh("git", "init", "-q")
        open(repo + "/a.py", "w").write("first line\n")
        sh("git", "add", "-A")
        sh("git", "-c", "user.name=t", "-c", "user.email=t@localhost", "commit", "-qm", "x")
        open(repo + "/dirty.py", "w").write("there before the task\n")
        task("start", "add things")  # the server is down: kept
        env["CAPTURE_URL"] = "http://127.0.0.1:%d" % port
        open(repo + "/a.py", "a").write("second line\n")
        open(repo + "/new.py", "w").write("kept line\ngone line\n")
        self.assertIn("3 lines added, test 0", task("end", "accept", "--test", "test -f new.py"))
        self.assertEqual(sh("git", "diff", "--cached", "--name-only"), "")
        open(repo + "/new.py", "w").write("kept line\n")
        sh("git", "add", "-A")
        sh("git", "-c", "user.name=t", "-c", "user.email=t@localhost", "commit", "-qm", "y")
        st = json.load(open(home + "/.coding-tasks.json"))
        st["ended"][0]["end"] -= 8 * 86400
        json.dump(st, open(home + "/.coding-tasks.json", "w"))
        self.assertIn("2 of 3 lines", task("survive"))
        for _ in range(100):
            rows = [json.loads(x) for x in open(root + "/tasks.jsonl")] if os.path.exists(root + "/tasks.jsonl") else []
            if len(rows) == 3:
                break
            time.sleep(0.02)
        self.assertEqual([r["event"] for r in rows], ["start", "end", "survive"])
        self.assertNotIn("there before", rows[1]["diff"])

    def test_exits_with_the_engine(self):
        e = subprocess.Popen(["sleep", "60"])
        port, _ = self.gateway(None, "--engine-pid", str(e.pid))
        self.assertTrue(raw(port, b"{}"))
        e.kill()
        e.wait()
        time.sleep(1.5)
        with self.assertRaises(OSError):
            raw(port, b"{}")

    def test_latency(self):
        port, _ = self.gateway()
        b = json.dumps({"messages": [{"role": "user", "content": "x" * 400000}]}).encode()

        def ms(p):
            t = time.perf_counter()
            raw(p, b)
            return (time.perf_counter() - t) * 1e3

        raw(port, b)
        d, v = [], []
        for _ in range(100):
            d.append(ms(self.up))
            v.append(ms(port))
            time.sleep(0.02)
        q = lambda x: statistics.quantiles(x, n=20)[18]
        print("\n400 KB request, ms: direct p50 %.2f p95 %.2f, gateway p50 %.2f p95 %.2f" % (statistics.median(d), q(d), statistics.median(v), q(v)))
        self.assertLess(q(v) - q(d), 5)


if __name__ == "__main__":
    unittest.main(warnings="ignore")
