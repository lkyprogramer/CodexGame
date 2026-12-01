"""Exercise the supplemental T59 client against loopback positive and negative controls."""
import json
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

CLIENT = Path(__file__).resolve().parents[1] / "tools/t59/t59_protocol_http.py"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        fault = self.server.fault
        if self.path == "/tokenize":
            if "prompt" in body:
                prompt = body["prompt"]
            elif "tool_calls" in body["messages"][-1]:
                middle = ('"a_second":3,"z_first":2' if fault == "keys" else '"z_first":2,"a_second":3')
                prompt = (
                    "<|message_system|><|content_text|>Thinking effort level: 0<|end_message|>"
                    "<|message_user|><|content_text|>Read the saved values.<|end_message|>"
                    '<|message_model|>read_values<|content_invoke_tool_json|>{"name":"read_values",'
                    '"args":{"a_nested":{' + middle + '},"z_outer":1}}<|end_message|><|content_model_end_sampling|>'
                )
            else:
                prompt = body["reasoning_effort"]
            self.reply({"tokens": list(prompt.encode()), "max_model_len": 10000})
            return
        if self.path == "/v1/chat/completions":
            count = body["max_completion_tokens"] or body["max_tokens"]
            if fault == "budget" and body["reasoning_effort"] == "high":
                count += 2
            self.completion(count, len(body["reasoning_effort"]))
            return
        if self.path == "/v1/completions" and body.get("stream"):
            self.long_prefill(len(body["prompt"]))
            return
        if self.path == "/v1/completions":
            self.connection.settimeout(0.03)
            try:
                half_closed = not self.connection.recv(1, socket.MSG_PEEK)
            except TimeoutError:
                half_closed = False
            finally:
                self.connection.settimeout(None)
            if body["max_tokens"] == 256:
                time.sleep(0.26)
                if half_closed and fault == "half close":
                    return
            self.completion(body["max_tokens"], 10, text="wrong" if fault == "follow-up" and self.server.resets else "1, 2,")
            return
        self.send_error(404)

    def reply(self, value):
        raw = json.dumps(value).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def completion(self, count, prompt_tokens, text="1, 2,"):
        self.reply({
            "choices": [{"finish_reason": "length", "text": text}],
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": count,
                "total_tokens": count + prompt_tokens,
            },
        })

    def event(self, phase, pos, rows, total):
        with self.server.log.open("a") as handle:
            print(f"prefill_block mode=plain phase={phase} pos={pos} rows={rows} total={total}", file=handle)

    def long_prefill(self, total):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self.connection.settimeout(0.05)
        for pos in range(0, total, 1000):
            self.event("target", pos, 1000, total)
            try:
                pending = self.connection.recv(1, socket.MSG_PEEK)
                if not pending:
                    return
            except TimeoutError:
                continue
            except ConnectionResetError:
                self.server.resets += 1
                if self.server.fault != "no cancel":
                    self.event("cancel", pos, 1000, total)
                if self.server.fault == "after cancel":
                    self.event("target", pos + 1000, 1000, total)
                return
        self.wfile.write(b'data: {"choices":[{"text":"1","finish_reason":"length"}]}\n\ndata: [DONE]\n\n')


class SupplementalHttpTest(unittest.TestCase):
    def exercise(self, fault=""):
        with tempfile.TemporaryDirectory(prefix="t59-protocol-") as directory:
            with HTTPServer(("127.0.0.1", 0), Handler) as server:
                server.fault = fault
                server.log = Path(directory) / "serve.log"
                server.resets = 0
                server.log.write_text("prefill_block mode=plain phase=cancel pos=0 rows=1000 total=9000\n")
                serving = threading.Thread(target=server.serve_forever)
                serving.start()
                try:
                    result = subprocess.run(
                        [sys.executable, "-I", str(CLIENT), f"http://127.0.0.1:{server.server_port}",
                         "--prefill-log", str(server.log), "--mode", "plain", "--timeout", "3"],
                        capture_output=True, text=True, timeout=10,
                    )
                finally:
                    server.shutdown()
                    serving.join()
                self.assertEqual(server.resets, 1, result.stdout + result.stderr)
                return result

    def test_all_checks_require_real_http(self):
        result = self.exercise()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("T59_PROTOCOL PASS (0 failures)", result.stdout)

    def test_observable_protocol_failures_are_rejected(self):
        for fault, expected in (
            ("keys", "nested_tool_keys"), ("budget", "thinking_budget"), ("half close", "half_close"),
            ("no cancel", "rst_prefill"), ("after cancel", "rst_prefill"), ("follow-up", "rst_prefill"),
        ):
            with self.subTest(fault=fault):
                result = self.exercise(fault)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn("FAIL " + expected + ":", result.stdout)
                self.assertIn("T59_PROTOCOL FAIL (1 failures)", result.stdout)


if __name__ == "__main__":
    unittest.main()
