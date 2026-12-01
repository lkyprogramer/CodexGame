"""Local fake OpenAI API exercises the installed Pi's real file tools."""
import argparse
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

PKG = Path(__file__).resolve().parents[1]
QCB = Path(os.environ.get("T60_QCB_ROOT", PKG.parent / "qwen38-coding-benchmark-4090-v1.0.0"))
sys.path.insert(0, str(PKG / "tools/t60"))
import run_pi
import tiny


class FakeModel(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append(body)
        step = sum(message["role"] == "tool" for message in body["messages"])
        tool = None
        if step == 0:
            tool = ("bash", {"command": "ls -la"})
        elif step == 1:
            tool = ("read", {"path": "app/config.py"})
        elif step == 2:
            edit = next(tool["function"]["parameters"]["properties"] for tool in body["tools"]
                        if tool["function"]["name"] == "edit")
            replacement = {"oldText": self.server.old, "newText": self.server.new}
            args = {"path": "app/config.py", "edits": [replacement]} if "edits" in edit else {
                "path": "app/config.py", **replacement,
            }
            tool = ("edit", args)
        elif step == 3:
            tool = ("bash", {"command": "python3 public_tests.py"})
        else:
            delta = {"role": "assistant", "content": "The local fixture changed the file."}
        if tool is not None:
            delta = {"role": "assistant", "tool_calls": [{
                "index": 0, "id": f"call_{self.server.arm}_{step}", "type": "function",
                "function": {"name": tool[0], "arguments": json.dumps(tool[1])},
            }]}
        frames = [
            {"choices": [{"index": 0, "delta": delta, "finish_reason": None}]},
            {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls" if tool else "stop"}]},
            {"choices": [], "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}},
        ]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for frame in frames:
            frame.update({"id": f"chatcmpl-{self.server.arm}-{step}", "object": "chat.completion.chunk",
                          "created": 1700000000, "model": "local-fixture"})
            self.wfile.write(b"data: " + json.dumps(frame).encode() + b"\n\n")
        self.wfile.write(b"data: [DONE]\n\n")


@unittest.skipUnless(QCB.is_dir() or "T60_QCB_ROOT" in os.environ, "QCB source package is required")
class PiHarness(unittest.TestCase):
    def test_all_frozen_oracles_accept_references_and_reject_empty(self):
        manifest = json.loads(tiny.MANIFEST.read_text())
        isolated = os.environ.get("T60_TEST_ISOLATED") == "1"

        def verify(*args):
            return tiny.verify(*args, run=lambda *a, **kw: run_pi.run_isolated(
                *a, **kw, isolated=isolated, launcher=None,
            ))

        for case in manifest["cases"]:
            with self.subTest(case=case["case_id"]), tempfile.TemporaryDirectory() as temp:
                task = tiny.case_inputs(QCB, case)
                submitted = Path(temp) / "submitted"
                shutil.copytree(task / "workspace", submitted)
                empty = verify(task, case, submitted, 30)
                self.assertFalse(empty["artifact_correct"], empty)
                for path in case["allowed_changes"]:
                    reference = (task / "reference" / path).read_bytes()
                    self.assertEqual(tiny.digest(reference), case["known_good_sha256"])
                    (submitted / path).write_bytes(reference)
                correct = verify(task, case, submitted, 30)
                self.assertTrue(correct["artifact_correct"], correct)

    def test_real_pi_uses_loopback_and_executes_tools(self):
        pi = os.environ.get("T60_TEST_PI")
        node = os.environ.get("T60_TEST_NODE")
        if not pi or not node:
            self.skipTest("set T60_TEST_PI and T60_TEST_NODE to test the pinned installed client")
        with HTTPServer(("127.0.0.1", 0), FakeModel) as server, tempfile.TemporaryDirectory() as tmp:
            server.requests = []
            task = QCB / "tasks/AT002"
            server.old = (task / "workspace/app/config.py").read_text()
            server.new = (task / "reference/app/config.py").read_text()
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            isolated = os.environ.get("T60_TEST_ISOLATED") == "1"
            arms = []
            freeze_workspace = run_pi.freeze_initial_workspace

            def inject_clock_skew(trial, work, mtime):
                # Actual metadata drift of exactly the path that appears as
                # '..' in ls. Exercise the same setup within one test minute.
                skew = 3600 if server.arm == "cand" else 0
                epoch = 1796031600 + skew
                os.utime(trial, (epoch, epoch))
                return freeze_workspace(trial, work, mtime)

            try:
                for arm in ("base", "cand"):
                    server.arm = arm
                    args = argparse.Namespace(
                        pi=Path(pi), node=Path(node), output=Path(tmp) / arm, qcb_root=QCB,
                        t59_run=None, server_sha256=None, url=f"http://127.0.0.1:{server.server_port}/v1",
                        context=16384, arm=arm, model="local-fixture",
                    )
                    with patch.object(run_pi, "freeze_initial_workspace", inject_clock_skew):
                        rc = run_pi.main(args, fixture=True, requested_cases={"AT002"}, exercise_isolation=isolated)
                    result = json.loads((args.output / "summary.json").read_text())[0]
                    evidence = args.output / "AT002"
                    self.assertEqual(rc, 0, (result, (evidence / "pi.stderr").read_text()))
                    self.assertEqual(result["mode"], "CPU_FIXTURE")
                    self.assertEqual(result["os_isolated"], isolated)
                    self.assertEqual(result["capture_status"], "PASS")
                    self.assertTrue(result["autonomous_complete"])
                    if isolated:
                        self.assertTrue(json.loads((args.output / "oracle-probe.json").read_text())["artifact_correct"])
                        probe = json.loads((args.output / "sandbox-probe.json").read_text())
                        self.assertTrue(probe["controller_read_denied"])
                        self.assertTrue(probe["controller_write_denied"])
                        self.assertTrue(probe["other_listening_loopback_denied"])
                    self.assertEqual(result["verifier"]["hidden_tests_passed"], 3)
                    self.assertEqual((evidence / "submission/app/config.py").read_text(), server.new)
                    self.assertEqual([event["tool_name"] for event in result["tool_events"] if event["type"].endswith("_end")],
                                     ["bash", "read", "edit", "bash"])
                    events = [json.loads(line) for line in (evidence / "pi.jsonl").read_text().splitlines()]
                    bash_result = next(event for event in reversed(events) if event["type"] == "tool_execution_end" and event["toolName"] == "bash")
                    self.assertIn("PUBLIC OK", json.dumps(bash_result))
                    self.assertFalse(bash_result.get("isError"), bash_result)
                    self.assertEqual(
                        [item["request_id"] for item in result["http_requests"]],
                        [f"chatcmpl-{arm}-{i}" for i in range(5)],
                    )
                    self.assertTrue(all(item["done"] for item in result["http_requests"]))
                    self.assertEqual((evidence / "http.jsonl").read_text().count("\n"), 5)
                    self.assertFalse((Path(tmp) / "paired-workspace").exists())
                    self.assertEqual(json.loads((args.output / "run.json").read_text())["engine_listen_port"], server.server_port)
                    initial = json.loads((evidence / "initial_workspace.json").read_text())
                    after_ls = (evidence / "http-002.request.json").read_text()
                    tool_result = json.loads(after_ls)["messages"][-1]
                    self.assertEqual(tool_result["role"], "tool")
                    self.assertTrue(any(line.endswith(" ..") for line in tool_result["content"].splitlines()))
                    arms.append((result, (evidence / "http-001.request.json").read_bytes(), initial, tool_result))
                    if os.environ.get("T60_SHOW_CPU_TRACE") == "1":
                        print((evidence / "pi.jsonl").read_text(), end="")
                        print(json.dumps(result, ensure_ascii=False))
                        print(json.dumps({"kind": "mtime_after_ls", "arm": arm,
                                          "body": after_ls, "initial": initial}, ensure_ascii=False))
                existing = Path(tmp) / "paired-workspace"
                existing.mkdir()
                sentinel = existing / "another-arm"
                sentinel.touch()
                args.output = Path(tmp) / "collision"
                with self.assertRaises(FileExistsError):
                    run_pi.main(args, fixture=True, requested_cases={"AT002"}, exercise_isolation=isolated)
                self.assertTrue(sentinel.is_file())
            finally:
                server.shutdown()
                thread.join()
            self.assertEqual(arms[0][0]["first_request_sha256"], arms[1][0]["first_request_sha256"])
            self.assertEqual(arms[0][1], arms[1][1])
            self.assertEqual(arms[0][3]["content"], arms[1][3]["content"])
            self.assertNotEqual(arms[0][3]["tool_call_id"], arms[1][3]["tool_call_id"])
            self.assertEqual(arms[0][2], arms[1][2])
            manifest = json.loads(tiny.MANIFEST.read_text())
            task = next(case for case in manifest["cases"] if case["case_id"] == "AT002")
            self.assertEqual(arms[0][2]["workspace_sha256"], task["sha256"]["workspace"])
            self.assertEqual(set(arms[0][2]["mtime_ns"].values()), {1796083200000000000})
            self.assertEqual(len(server.requests), 10)
            for body in server.requests:
                self.assertTrue(body["stream"])
                self.assertEqual(body["model"], "local-fixture")
                self.assertEqual(body["temperature"], 0)
                self.assertEqual(body["max_tokens"], 1024)
                self.assertEqual(body["reasoning_effort"], "none")
                self.assertTrue(any("Date: 2026-12-01" in str(m["content"]) for m in body["messages"] if m["role"] == "system"))
    def test_gate_requires_both_live_verdicts_and_exact_served_sha(self):
        with tempfile.TemporaryDirectory() as temp:
            records = Path(temp)
            archived = PKG / "tools/t59/results"
            for path in archived.glob("*.txt"):
                shutil.copy2(path, records / path.name)
            with self.assertRaises((ValueError, OSError)):
                run_pi.admit(records, "0" * 64)
            hashes = {}
            identities = []
            for arm, commit in (("base", "d735c91"), ("cand", "1234567")):
                data = f"isolated CPU identity fixture {arm}".encode()
                (records / f"astral-{arm}").write_bytes(data)
                hashes[arm] = tiny.digest(data)
                identities.append(f"{arm} {commit} {hashes[arm]}\n")
            (records / "identity.txt").write_text("".join(identities))
            (records / "outer_exit_code.txt").write_text("0\n")
            (records / "lifecycle.txt").write_text("".join(
                f"{arm} {mode} pid={i} ready=1 completed=1 rc=-15\n"
                for i, (arm, mode) in enumerate(
                    ((arm, mode) for arm in ("base", "cand") for mode in ("draft", "plain")), 100
                )
            ))
            with self.assertRaisesRegex(ValueError, "live recheck did not pass"):
                run_pi.admit(records, hashes["cand"])
            (records / "protocol_exit_codes.txt").write_text("cand draft rc=0\ncand plain rc=0\n")
            for mode in ("draft", "plain"):
                (records / f"cand-{mode}-protocol.txt").write_text("".join(
                    f"PASS {name}: CPU gate fixture\n"
                    for name in ("nested_tool_keys", "thinking_budget", "half_close", "rst_prefill")
                ) + "T59_PROTOCOL PASS (0 failures)\n")
            self.assertEqual(run_pi.admit(records, hashes["cand"]), hashes)
            with self.assertRaisesRegex(ValueError, "served binary SHA differs"):
                run_pi.admit(records, hashes["base"])

    def test_live_admission_rejects_missing_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises((ValueError, OSError)):
                run_pi.admit(Path(tmp), "0" * 64)
            with self.assertRaises(ValueError):
                run_pi.endpoint("https://api.openai.com/v1")


if __name__ == "__main__":
    unittest.main()
