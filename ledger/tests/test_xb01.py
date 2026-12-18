#!/usr/bin/env python3
"""Tests for tools/q4/xb01_client.py and xb01_report.py: the client against a fake streaming server, then the report."""
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools", "q4"))
import xb01_client as client  # noqa: E402
import xb01_report as report  # noqa: E402


class Fake(BaseHTTPRequestHandler):
    reason = "length"  # not "finish": that is BaseRequestHandler.finish()

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        n = body["max_tokens"]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()

        def ev(obj):
            self.wfile.write(("data: %s\n\n" % obj).encode())
            self.wfile.flush()
        for i in range(n):
            ev(json.dumps({"id": "cmpl-1", "choices": [{"index": 0, "text": "ab", "finish_reason": None}]}))
        ev(json.dumps({"id": "cmpl-1", "choices": [{"index": 0, "text": "", "finish_reason": Fake.reason}]}))
        ev(json.dumps({"id": "cmpl-1", "choices": [], "usage": {"prompt_tokens": len(body["prompt"]), "completion_tokens": n}}))
        ev("[DONE]")


class XbTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.q = os.path.join(self.d, "q")
        self.xi = os.path.join(self.d, "xi")
        os.makedirs(self.q)
        os.makedirs(self.xi)
        files = {}
        for name, n in (("tok_1024.ink.ids", 5), ("tok_1024.q4.ids", 5), ("txt_1024.q4.ids", 4), ("tok_204800.ink.ids", 7), ("tok_204800.q4.ids", 7), ("txt_204800.q4.ids", 6)):
            with open(os.path.join(self.xi, name), "w") as f:
                f.write(" ".join(str(i + 1) for i in range(n)))
            files[name] = {"sha256": "x", "tokens": n, "text_bytes": 10 * n}
        with open(os.path.join(self.xi, "manifest.json"), "w") as f:
            json.dump({"files": files}, f)
        with open(os.path.join(self.q, "identity.txt"), "w") as f:
            f.write("id\n")
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d" % self.srv.server_address[1]
        Fake.reason = "length"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        shutil.rmtree(self.d)

    def cases(self, name, specs):
        cs = [{"tag": t, "ids": os.path.join(self.xi, p), "speculative": s, "max_tokens": 256, "rounds": 3} for t, p, s in specs]
        with open(os.path.join(self.q, name + ".cases.json"), "w") as f:
            json.dump(cs, f)
        return cs

    def needles(self, path, found=True, finish="stop"):
        with open(path, "w") as f:
            for t in (32768, 65536, 131072, 204800):
                for m, ds in (("single", 5), ("vt", 2)):
                    for _ in range(ds):
                        f.write(json.dumps({"mode": m, "tokens_target": t, "found": found, "fit_ok": True, "finish": finish}) + "\n")

    def run_all(self):
        plan = {"I1": [("tok1024.plain", "tok_1024.ink.ids", False), ("tok1024.spec", "tok_1024.ink.ids", True)],
                "I2": [("tok204800.plain", "tok_204800.ink.ids", False), ("tok204800.spec", "tok_204800.ink.ids", True)],
                "Q1": [("tok1024.plain", "tok_1024.q4.ids", False), ("tok1024.spec", "tok_1024.q4.ids", True),
                       ("txt1024.plain", "txt_1024.q4.ids", False), ("txt1024.spec", "txt_1024.q4.ids", True)],
                "Q2": [("tok204800.plain", "tok_204800.q4.ids", False), ("txt204800.plain", "txt_204800.q4.ids", False)],
                "P0": [("p%d.spec" % i, "tok_1024.q4.ids", True) for i in range(6)],
                "P1": [("p%d.spec" % i, "tok_1024.q4.ids", True) for i in range(6)]}
        for name, specs in plan.items():
            client.run(self.url, self.cases(name, specs), os.path.join(self.q, name + ".jsonl"))
        self.needles(os.path.join(self.q, "HI.jsonl"))
        self.needles(os.path.join(self.d, "H_k.jsonl"), found=False)
        return report.main([self.q, os.path.join(self.d, "H_k.jsonl"), os.path.join(self.d, "out")])

    def test_valid_run_and_tables(self):
        self.assertEqual(self.run_all(), 0)
        with open(os.path.join(self.d, "out.json")) as f:
            res = json.load(f)
        self.assertTrue(res["valid"], res["errors"])
        rows = report.lines(os.path.join(self.q, "I1.jsonl"))
        self.assertEqual([r["round"] for r in rows], [1, 1, 2, 2, 3, 3])  # round-major order
        self.assertTrue(all(r["completion_tokens"] == 256 and r["output_bytes"] == 512 for r in rows))
        t = res["tables"]
        self.assertIn("spec_speedup", t["tok"]["1024"]["inkling"])
        self.assertIn("inkling", t["txt"]["204800"])  # Inkling's tok rows fill the same-text matrix
        self.assertEqual(t["txt"]["1024"]["qwen4"]["plain"]["prompt_tokens"], 4)
        self.assertEqual(t["txt"]["1024"]["qwen4"]["plain"]["text_bytes"], 40)
        self.assertNotIn("spec", t["tok"]["204800"]["qwen4"])
        self.assertEqual(res["needle"]["inkling"]["204800"]["single"], [5, 5])
        self.assertEqual(res["needle"]["qwen4"]["32768"]["vt"], [0, 2])
        self.assertIn("switch_short_to_p0", res["p_rule"])
        with open(os.path.join(self.d, "out.md")) as f:
            self.assertTrue(f.read().startswith("# XB-01"))

    def test_finish_not_length_is_invalid(self):
        Fake.reason = "stop"
        self.assertEqual(self.run_all(), 1)
        with open(os.path.join(self.d, "out.json")) as f:
            self.assertTrue(any("finish" in e for e in json.load(f)["errors"]))

    def test_truncated_needle_answers_are_invalid(self):
        self.assertEqual(self.run_all(), 0)
        self.needles(os.path.join(self.q, "HI.jsonl"), finish="length")
        out = os.path.join(self.d, "out3")
        self.assertEqual(report.main([self.q, os.path.join(self.d, "H_k.jsonl"), out]), 1)
        with open(out + ".json") as f:
            self.assertTrue(any("did not finish" in e for e in json.load(f)["errors"]))
        rerun = os.path.join(self.d, "HI2.jsonl")
        self.needles(rerun)
        self.assertEqual(report.main([self.q, os.path.join(self.d, "H_k.jsonl"), out, rerun]), 0)

    def test_missing_round_is_invalid(self):
        self.run_all()
        p = os.path.join(self.q, "Q2.jsonl")
        with open(p) as f:
            rows = f.readlines()
        with open(p, "w") as f:
            f.writelines(rows[:-1])
        out = os.path.join(self.d, "out2")
        self.assertEqual(report.main([self.q, os.path.join(self.d, "H_k.jsonl"), out]), 1)
        with open(out + ".json") as f:
            self.assertTrue(any("2 rounds" in e for e in json.load(f)["errors"]))


if __name__ == "__main__":
    unittest.main()
