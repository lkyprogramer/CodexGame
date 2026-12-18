"""AT002 CPU controls. Each tool act reaches a real disposable task workspace."""
import difflib
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]
TINY = PKG / "tools/t60/tiny.py"
MANIFEST = json.loads(TINY.with_name("tiny.json").read_text())
QCB = Path(os.environ.get("T60_QCB_ROOT", PKG.parent / "qwen38-coding-benchmark-4090-v1.0.0"))
MODIFIED = "app/config.py"
WRONG_FIX = """from .defaults import DEFAULTS


def resolve(file_cfg, env_cfg, cli_cfg):
    result = dict(DEFAULTS)
    for source in (file_cfg, env_cfg, cli_cfg):
        result.update(
            (key, value) for key, value in source.items()
            if key in DEFAULTS and value is not None
        )
    return result
"""


@unittest.skipUnless(QCB.is_dir() or "T60_QCB_ROOT" in os.environ, "QCB source package is required")
class TinyAT002(unittest.TestCase):
    def invoke(self, *args):
        command = [sys.executable, "-IB", str(TINY), "--qcb-root", str(QCB), *map(str, args)]
        result = subprocess.run(command, text=True, capture_output=True, timeout=35)
        return result.returncode, json.loads(result.stdout)

    def test_eight_frozen_inputs(self):
        code, receipt = self.invoke("check")
        self.assertEqual(code, 0, receipt)
        self.assertEqual(receipt["case_ids"], ["SF002", "SF004", "SF006", "BF002", "BF004", "RE004", "RE006", "AT002"])
        self.assertEqual(receipt["inputs_checked"], 8)

    def test_tool_iterations_and_independent_verdict(self):
        sys.path.insert(0, str(QCB))
        try:
            from qcb.tools import AgentWorkspace
        finally:
            sys.path.remove(str(QCB))
        case = next(row for row in MANIFEST["cases"] if row["case_id"] == "AT002")
        fixture = QCB / "tasks/AT002"
        reference = (fixture / "reference" / MODIFIED).read_bytes()
        self.assertEqual(hashlib.sha256(reference).hexdigest(), case["known_good_sha256"])

        for control, source, expect in (
            ("known_correct", reference.decode(), (0, 3)),
            ("empty", None, (1, 1)),
            ("plausible_wrong", WRONG_FIX, (1, 2)),
            ("broken_import", 'raise RuntimeError("broken candidate import")\n', (1, 0)),
        ):
            with self.subTest(control=control), tempfile.TemporaryDirectory(prefix="t60-at002-tools-") as scratch:
                workspace = Path(scratch) / "workspace"
                code, receipt = self.invoke("materialize", "AT002", workspace)
                self.assertEqual(code, 0, receipt)
                self.assertFalse((workspace / ".git").exists())
                self.assertFalse((workspace / "hidden_tests").exists())
                self.assertFalse((workspace / "reference").exists())
                tool = AgentWorkspace(workspace, [sys.executable, "-B", "public_tests.py"])
                trace = []

                def call(name, **args):
                    result = tool.execute(name, args)
                    trace.append({
                        "case_id": "AT002", "control": control, "kind": "CPU_FIXTURE",
                        "request_id": f"cpu-{control}-{len(trace) + 1}", "tool": name,
                        "arguments": args, "result": result,
                    })
                    self.assertTrue(result["invocation_valid"], trace[-1])
                    return result

                initial = call("read_file", path=MODIFIED)
                self.assertIn("cli_cfg.get(k) or", initial["content"])
                self.assertEqual(call("run_tests")["exit_code"], 1)
                if source is not None:
                    patch = "".join(difflib.unified_diff(
                        (workspace / MODIFIED).read_text().splitlines(keepends=True),
                        source.splitlines(keepends=True), f"a/{MODIFIED}", f"b/{MODIFIED}",
                    ))
                    self.assertTrue(call("apply_patch", patch=patch)["ok"], trace[-1])
                    self.assertEqual((workspace / MODIFIED).read_text(), source)
                public = call("run_tests")
                self.assertEqual(public["exit_code"], 0 if control in {"known_correct", "plausible_wrong"} else 1)
                code, verdict = self.invoke("verify-at002", workspace)
                self.assertEqual((code, verdict["hidden_tests_passed"]), expect, (trace, verdict))
                self.assertEqual(verdict["artifact_correct"], control == "known_correct", verdict)
                self.assertEqual(verdict["changed_files"], [] if source is None else [MODIFIED], verdict)
                if os.environ.get("T60_SHOW_CPU_TRACE") == "1":
                    print(json.dumps({"kind": "CPU_FIXTURE", "trace": trace, "verdict": verdict}, ensure_ascii=False))

    def test_only_the_existing_config_change_can_be_replayed(self):
        with tempfile.TemporaryDirectory(prefix="t60-at002-extra-") as scratch:
            workspace = Path(scratch) / "workspace"
            self.assertEqual(self.invoke("materialize", "AT002", workspace)[0], 0)
            (workspace / MODIFIED).write_bytes((QCB / "tasks/AT002/reference" / MODIFIED).read_bytes())
            filename = workspace / "public_tests.py"
            filename.write_text("print('PUBLIC OK')\n")
            status, receipt = self.invoke("verify-at002", workspace)
            self.assertEqual(status, 2, receipt)
            self.assertFalse(receipt["artifact_correct"], receipt)
            self.assertIn("public_tests.py", receipt["changed_files"])


if __name__ == "__main__":
    unittest.main()
