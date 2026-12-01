import hashlib
import http.client
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/t60"))
from check_arm_engine import check_arm
from t60_http import Server


class Model(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_args):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        if self.server.stall != "headers":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
        if self.server.stall:
            self.server.started.set()
            self.connection.settimeout(4)
            try:
                if self.connection.recv(1) == b"":
                    self.server.cancelled.set()
            except ConnectionResetError:
                self.server.cancelled.set()
            return
        for index, rid in enumerate(self.server.ids):
            event = {"id": rid, "choices": [{"finish_reason": "stop" if index else None}]}
            self.wfile.write(b"data: " + json.dumps(event).encode() + b"\n\n")
        self.wfile.write(b"data: [DONE]\n\n")


class RelayTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.model = ThreadingHTTPServer(("127.0.0.1", 0), Model)
        self.model.stall = False
        self.model.started = threading.Event()
        self.model.cancelled = threading.Event()
        self.model.ids = ["chatcmpl-1", "chatcmpl-1"]
        self.worker = threading.Thread(target=self.model.serve_forever, kwargs={"poll_interval": 0.02})
        self.worker.start()
        self.addCleanup(self.close_model)
        self.relay = Server(self.model.server_port, "test", {"temperature": 0, "reasoning_effort": "none",
                            "max_tokens": 4, "system_prompt_date": "2026-12-01"}, Path(self.tmp.name), 10)
        self.thread = threading.Thread(target=self.relay.serve_forever, kwargs={"poll_interval": 0.02})
        self.thread.start()
        self.addCleanup(self.close_relay)

    def close_model(self):
        self.model.shutdown()
        self.worker.join()
        self.model.server_close()

    def close_relay(self):
        if self.thread.is_alive():
            self.relay.stop_and_join()
            self.thread.join()

    def request(self):
        client = http.client.HTTPConnection("127.0.0.1", self.relay.server_port, timeout=4)
        self.addCleanup(client.close)
        client.request("POST", "/v1/chat/completions", json.dumps({
            "model": "test", "temperature": 0, "reasoning_effort": "none", "max_tokens": 4, "stream": True,
            "messages": [{"role": "system", "content": "Date: 2026-12-01"}],
        }), {"Authorization": "Bearer t60-local"})
        return client

    def consume(self):
        with self.request().getresponse() as resp:
            return resp.read()

    def test_done_delimiter_and_unique_ids(self):
        self.assertTrue(self.consume().endswith(b"data: [DONE]\n\n"))
        self.model.ids = ["chatcmpl-2", "chatcmpl-2"]
        self.consume()
        self.close_relay()
        self.assertEqual([r["request_id"] for r in self.relay.records], ["chatcmpl-1", "chatcmpl-2"])
        self.assertTrue(all(r["done"] and not r.get("error") for r in self.relay.records))

    def test_drift_and_reuse_are_ineligible(self):
        self.model.ids = ["chatcmpl-1", "chatcmpl-other"]
        self.consume()
        self.model.ids = ["chatcmpl-1"]
        self.consume()
        self.close_relay()
        self.assertIn("changed", self.relay.records[0]["error"])
        self.assertIn("reused", self.relay.records[1]["error"])
        self.assertFalse(any(r.get("done") for r in self.relay.records))

    def test_stalled_upstream_is_cancelled_and_receipt_settled(self):
        self.model.stall = True
        client = self.request()
        self.assertTrue(self.model.started.wait(2))
        with client.getresponse():
            self.close_relay()
        self.assertTrue(self.model.cancelled.wait(2))
        [saved] = [json.loads(line) for line in (Path(self.tmp.name) / "http.jsonl").read_text().splitlines()]
        self.assertEqual(saved, self.relay.records[0])
        self.assertFalse(saved.get("done"))
        self.assertIn("error", saved)
        self.assertTrue(saved["relay_cancelled"])
        self.assertFalse(self.relay.downstreams or self.relay.upstreams)

    def test_cancels_upstream_before_headers_and_finishes_audit(self):
        self.model.stall = "headers"
        self.request()
        self.assertTrue(self.model.started.wait(2))
        self.close_relay()
        self.assertTrue(self.model.cancelled.wait(2))
        saved = json.loads((Path(self.tmp.name) / "http.jsonl").read_text())
        self.assertTrue(saved["relay_cancelled"])
        self.assertIn("error", saved)
        self.assertNotIn("done", saved)


class CorrelationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.arm = Path(self.tmp.name) / "arm"
        self.arm.mkdir()
        self.engine = Path(self.tmp.name) / "engine"
        self.engine.mkdir()
        self.cases = [f"SF{i:03}" for i in range(8)]
        self.boot = "0000000000000003"
        self.sha = "a"*64
        self.write(self.arm / "run.json", {"mode": "T60", "os_isolated": True, "arm": "cand", "engine_listen_port": 9011, "case_ids": self.cases,
                   "model": "test", "context": 40, "server_sha256": self.sha})
        self.body = json.dumps({"model": "test", "max_tokens": 3}).encode()
        self.req = {"sequence": 1, "request_sha256": hashlib.sha256(self.body).hexdigest(), "request_id": "chatcmpl-1", "model": "test", "max_tokens": 3,
                    "finish_reason": "tool_calls", "done": True, "usage": {"prompt_tokens": 11, "completion_tokens": 2}}
        (self.arm / self.cases[0]).mkdir()
        self.summary = [{"case_id": self.cases[0], "status": "NOT_RUN", "capture_status":"PASS", "capture_complete":True, "terminal_ok": True, "pi_rc": 0, "timed_out": False, "verifier":{"artifact_correct":True}, "http_requests":[self.req]},
                        *[{"case_id": s, "status": "NOT_RUN", "capture_status": "NOT_RUN"} for s in self.cases[1:]]]
        self.raw()
        (self.arm / self.cases[0] / "http-001.request.json").write_bytes(self.body)
        self.response()
        self.rows = [{"version": 1, "boot": self.boot, "request_id": "chatcmpl-1", "event": name, "data": data} for name, data in [
            ("request_queued", {"mode": "spec", "prompt_tokens": 11, "max_tokens": 3}),
            ("kv_layout", {"mode": "spec", "capacity": 40}),
            ("request_end", {"phase": "worker", "finish": "stop", "worker_enqueued_tokens": 2})]]
        self.ident = {"arm": "cand", "boot": self.boot, "pid": 94, "exe_sha256": self.sha, "listen_port": 9011,
                      "model": "test", "context": 40, "mode": "spec", "server_rc": -15}
        self.write(self.engine / "identity.json", {"arm":"cand","pid":94,"sha256":self.sha,"port":9011})
        (self.engine / "server-exit.txt").write_text("-15\n")
        self.seal()

    def write(self, path, value):
        path.write_text(json.dumps(value))

    def raw(self):
        self.write(self.arm / "summary.json", self.summary)
        (self.arm / self.cases[0] / "http.jsonl").write_text(json.dumps(self.req)+"\n")

    def response(self):
        path = self.arm / self.cases[0] / "http-001.response"
        events = [dict(id="chatcmpl-1", choices=[{"finish_reason":"tool_calls"}]),
                  dict(id="chatcmpl-1", usage=self.req["usage"], choices=[])]
        path.write_text("".join("data: "+json.dumps(e)+"\n\n" for e in events)+"data: [DONE]\n\n")

    def seal(self):
        log = ("\n".join(json.dumps(r) for r in self.rows)+"\n").encode()
        (self.engine / "requests.jsonl").write_bytes(log)
        self.ident["requests_sha256"] = hashlib.sha256(log).hexdigest()
        self.write(self.engine / "service_identity.json", self.ident)

    def test_matches_real_shape_and_counts_unstarted_cases(self):
        result = check_arm(self.arm, self.engine)
        self.assertEqual((result["planned"], result["attempted"], result["requests"][0]["boot"]), (8, 1, self.boot))

    def test_fails_wrong_pid_identity_boot_mode_or_missing_logs(self):
        for key, value in [("exe_sha256", "b"*64), ("boot", "0000000000000004"), ("mode", "plain"), ("pid", 0)]:
            old, self.ident[key] = self.ident[key], value
            self.seal()
            with self.subTest(key=key), self.assertRaises(ValueError):
                check_arm(self.arm, self.engine)
            self.ident[key] = old
        self.seal()
        (self.engine / "requests.jsonl").write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "digest"):
            check_arm(self.arm, self.engine)

    def test_rejects_changed_raw_request_or_remote_port(self):
        opts = json.loads((self.arm / "run.json").read_text())
        self.write(self.arm / "run.json", dict(opts, engine_listen_port=8001))
        with self.assertRaisesRegex(ValueError, "remote port"):
            check_arm(self.arm, self.engine)
        self.write(self.arm / "run.json", opts)
        (self.arm / self.cases[0] / "http-001.request.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "raw Pi request"):
            check_arm(self.arm, self.engine)

    def test_rejects_duplicate_or_mismatched_http_join(self):
        self.req["usage"]["completion_tokens"] = 3
        self.raw()
        self.response()
        with self.assertRaisesRegex(ValueError, "usage"):
            check_arm(self.arm, self.engine)
        self.req["usage"]["completion_tokens"] = 2
        self.raw()
        self.response()
        extra = dict(self.req, sequence=2)
        self.summary[0]["http_requests"].append(extra)
        self.raw()
        with (self.arm / self.cases[0] / "http.jsonl").open("a") as f:
            f.write(json.dumps(extra)+"\n")
        with self.assertRaisesRegex(ValueError, "reused"):
            check_arm(self.arm, self.engine)


if __name__ == "__main__":
    unittest.main()
