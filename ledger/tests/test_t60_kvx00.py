import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/t60"))
import kvx00 as k


class LocalTokenizer(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, obj):
        body = k.canonical(obj)
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.server.paths.append(self.path)
        if self.path != "/v1/models":
            self.send_error(404)
            return
        self.reply({"data": [{"id": "mock", "max_model_len": 16384}]})

    def do_POST(self):
        self.server.paths.append(self.path)
        if self.path != "/tokenize":
            self.send_error(404)
            return
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.inputs.append(body)
        if body not in self.server.responses:
            self.send_error(400)
            return
        ids = self.server.responses[body]
        self.reply({"tokens": ids, "count": len(ids), "max_model_len": 16384})


def block(i, begin, count, total, target, draft=None, cancelled=None):
    end = begin + count
    return {"event": "prefill_block", "elapsed_us": 100 * (i + 1), "data": {"block": i, "begin": begin, "rows": count,
            "target_consumed_end": end, "committed_end": begin if cancelled else end,
            "cancelled_before": cancelled, "block_us": total, "target_us": target, "draft_us": draft}}


class KVXTests(unittest.TestCase):
    def fixture(self, parent, base_url):
        arm, engine = parent / "arm", parent / "engine"
        arm.mkdir()
        engine.mkdir()
        case_ids = ["AT002", "SF002", "SF004", "SF006", "BF002", "BF004", "RE004", "RE006"]
        (arm / "run.json").write_bytes(k.canonical({"mode": "T60", "os_isolated": True, "arm": "base",
            "model": "mock", "url": base_url, "server_sha256": "a" * 64, "context": 16384,
            "engine_listen_port": 8794, "case_ids": case_ids}))
        directory = arm / case_ids[0]
        directory.mkdir()
        requests, names, trace = [], {}, []
        for i, (ids, split) in enumerate((
            ([1, 2, 3, 5, 6], [(2, 12, 7), (3, 30, 19)]),
            ([1, 2, 3, 7, 8, 9], [(2, 12, 7), (2, 17, 9), (2, 50, 31)]),
        ), start=1):
            rid = f"chatcmpl-{i}"
            # Deliberately preserve non-alphabetic nested keys and whitespace.
            body = ('{"model": "mock",  "stream": true, "max_tokens": 5, "messages": ' +
                    f'[{{"role":"user","content":"第{i}轮"}}], "tools":[{{"z":{{"b":1,"a":2}}}}]}}').encode()
            names[body] = ids
            (directory / f"http-{i:03}.request.json").write_bytes(body)
            usage = {"prompt_tokens": len(ids), "completion_tokens": 2, "total_tokens": len(ids) + 2}
            (directory / f"http-{i:03}.response").write_bytes(
                b"data: " + k.canonical({"id": rid, "choices": [{"finish_reason": "stop"}], "usage": usage}) +
                b"\n\ndata: [DONE]\n\n"
            )
            requests.append({"sequence": i, "request_id": rid, "request_sha256": k.sha(body), "model": "mock",
                             "max_tokens": 5, "done": True, "usage": usage, "finish_reason": "stop"})
            ev = [{"event": "request_queued", "data": {"mode": "plain", "prompt_tokens": len(ids), "max_tokens": 5}},
                  {"event": "kv_layout", "data": {"capacity": 16384, "mode": "plain"}}]
            cursor = 0
            for j, (chunk, total, target) in enumerate(split):
                ev.append(block(j, cursor, chunk, total, target))
                cursor += chunk
            ev.append({"event": "request_end", "data": {"phase": "worker", "finish": "stop", "worker_enqueued_tokens": 2}})
            trace.extend({**event, "version": 1, "boot": "b" * 16, "request_id": rid} for event in ev)
        (directory / "http.jsonl").write_bytes(b"\n".join(k.canonical(row) for row in requests) + b"\n")
        summary = [{"case_id": "AT002", "capture_status": "PASS", "capture_complete": True, "terminal_ok": True,
                    "pi_rc": 0, "timed_out": False, "verifier": {"artifact_correct": True}, "http_requests": requests}]
        summary.extend({"case_id": case, "capture_status": "NOT_RUN"} for case in case_ids[1:])
        (arm / "summary.json").write_bytes(k.canonical(summary))
        log = b"\n".join(k.canonical(row) for row in trace) + b"\n"
        (engine / "requests.jsonl").write_bytes(log)
        (engine / "identity.json").write_bytes(k.canonical({"arm": "base", "pid": 99, "sha256": "a" * 64, "port": 8794}))
        (engine / "server-exit.txt").write_text("143\n")
        (engine / "service_identity.json").write_bytes(k.canonical({"arm": "base", "pid": 99, "exe_sha256": "a" * 64,
            "listen_port": 8794, "server_rc": 143, "boot": "b" * 16, "mode": "plain", "model": "mock",
            "context": 16384, "requests_sha256": k.sha(log)}))
        return arm, engine, names

    def test_exact_wire_replay_and_only_whole_blocks(self):
        with tempfile.TemporaryDirectory() as tmp, HTTPServer(("127.0.0.1", 0), LocalTokenizer) as server:
            url = f"http://127.0.0.1:{server.server_port}/v1"
            arm, engine, names = self.fixture(Path(tmp), url)
            server.responses, server.paths, server.inputs = names, [], []
            serving = threading.Thread(target=server.serve_forever)
            serving.start()
            try:
                self.assertRaisesRegex(ValueError, "URL differs", k.collect, arm, "http://127.0.0.1:1/v1")
                receipt = k.collect(arm, url)
            finally:
                server.shutdown()
                serving.join()
            self.assertEqual(server.paths, ["/v1/models", "/tokenize", "/tokenize"])
            self.assertEqual(server.inputs, list(names))
            file = Path(tmp) / "tokens.json"
            file.write_bytes(k.canonical(receipt))
            result = k.measure(arm, engine, file, Path(k.__file__).with_name("check_arm_engine.py"))
            (pair,) = result["adjacent_request_pairs"]
            self.assertEqual(pair["lcp_tokens"], 3)
            self.assertEqual(pair["fully_covered_current_blocks"], [0])
            self.assertEqual(pair["crossing_block_excluded"], 1)
            self.assertEqual(pair["potential_full_block_us"], 12)
            self.assertEqual(pair["potential_target_us"], 7)
            self.assertEqual(pair["observed_saved_block_us"], 0)

            receipt["captured"][0]["tokens"][0] = 999
            file.write_bytes(k.canonical(receipt))
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                k.measure(arm, engine, file, Path(k.__file__).with_name("check_arm_engine.py"))

    def test_uncommitted_prefill_never_counts(self):
        records = [block(0, 0, 2, 5, 3), block(1, 2, 2, 10, 8, cancelled="draft"),
                   {"event": "request_end", "data": {"phase": "worker", "finish": "cancelled"}}]
        events, covered = k.blocks_for(records, 4, "chatcmpl-2")
        self.assertEqual(covered, 2)
        self.assertFalse(events[1]["committed"])
        records[-1]["data"]["finish"] = "stop"
        with self.assertRaisesRegex(ValueError, "lacks full measured prefill"):
            k.blocks_for(records, 4, "chatcmpl-2")

    def test_prevents_tally_on_non_contiguous_blocks(self):
        records = [block(0, 0, 3, 5, 3), block(1, 2, 2, 10, 8),
                   {"event": "request_end", "data": {"phase": "worker", "finish": "stop"}}]
        with self.assertRaisesRegex(ValueError, "invalid prefill block coverage"):
            k.blocks_for(records, 4, "chatcmpl-2")


if __name__ == "__main__":
    unittest.main()
