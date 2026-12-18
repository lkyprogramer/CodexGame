"""Exercise the T53 collector with CPU command fixtures."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1] / "tools/t53"

ASTRAL = """#!/usr/bin/env python3
import json
import os
from pathlib import Path
import time
import sys
command = sys.argv[1]
n = int(sys.argv[-2])
length = len(Path(sys.argv[-1][1:]).read_text().split())
mode = os.environ["FIXTURE_MODE"]
if mode == "missing":
    sys.exit(0)
if mode == "wrong-length":
    length -= 1
print("tokens:" if command == "generate" else "spec tokens:", json.dumps([1] * n))
if command == "generate":
    timing = f"prompt {length} tok in 0.100 s; decode {n-1} tok at 123.4 tok/s"
    if "ASTRAL_WARM_PREFILL" in os.environ:
        warm = os.environ["ASTRAL_WARM_PREFILL"]
        print(f"prefill {warm} tokens: 30.0 ms (166666 tok/s)")
else:
    timing = f"run 0: prefill {length} tok 100.0 ms; decode {n-1} tok in 0.400 s = 300.0 tok/s; 80 rounds, 1.50 tokens/round, acceptance 50.0% of 150 verified drafts"
    if "ASTRAL_SPEC_NO_CHECK" not in os.environ:
        print(f"plain decode {n-1} tok at 123.4 tok/s; spec output equals plain greedy for the first {n} / {n} tokens")
print(timing)
print("cache=" + os.environ.get("ASTRAL_KV8", "f16"))
if mode == "duplicate":
    print(timing)
print("cache=" + os.environ.get("ASTRAL_KV8", "f16"))
if mode == "bad-rc":
    sys.exit(42)
if "T53_FIXTURE_RUNNING" in os.environ:
    sentinel = Path(os.environ["T53_FIXTURE_RUNNING"])
    sentinel.write_text(str(os.getpid()))
    ack = sentinel.with_suffix(".sampled")
    for _ in range(200):
        if ack.exists():
            break
        time.sleep(0.01)
    else:
        sys.exit("fixture monitor never sampled the test process")
    ack.unlink()
    sentinel.unlink()
"""

SMI = """#!/usr/bin/env python3
import os
from pathlib import Path
import sys
if sys.argv[1].startswith("--query-gpu"):
    print("555.55, 1 MiB")
else:
    sentinel = Path(os.environ["T53_FIXTURE_RUNNING"])
    if sentinel.exists():
        pid = sentinel.read_text()
        if pid:
            if os.environ["FIXTURE_MODE"] != "no-memory":
                print(pid + ", 1024")
            sentinel.with_suffix(".sampled").touch()
    print("100, 8192")
"""


NSYS = """#!/usr/bin/env python3
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

args = sys.argv[1:]
if args == ["--version"]:
    print("Nsight mock")
    sys.exit(0)
output = Path(args[args.index("-o") + 1])
mode = os.environ["FIXTURE_MODE"]
if args[0] == "profile":
    result = subprocess.run(args[args.index("-o") + 2:])
    output.with_suffix(".nsys-rep").write_text("fixture report")
    sys.exit(42 if mode == "bad-profile" else result.returncode)
if args[0] == "export":
    with sqlite3.connect(output) as db:
        db.execute("CREATE TABLE StringIds(id INT, value TEXT)")
        db.execute("CREATE TABLE CUPTI_ACTIVITY_KIND_RUNTIME(start INT, end INT, nameId INT, correlationId INT)")
        names = ("cuStreamBeginCapture", "cuStreamEndCapture", "cuGraphInstantiateWithFlags",
                 "cuGraphLaunch", "cuStreamSynchronize", "cuGraphExecDestroy")
        if mode == "no-graphs":
            names = ("cuMemAlloc",)
        for num, name in enumerate(names):
            db.execute("INSERT INTO StringIds VALUES (?, ?)", (num, name))
            db.execute("INSERT INTO CUPTI_ACTIVITY_KIND_RUNTIME VALUES (?, ?, ?, ?)",
                       (num * 100 + 1, num * 100 + 40, num, num))
    sys.exit(43 if mode == "bad-export" else 0)
raise SystemExit("unrecognized mocked nsys subcommand")
"""


class T53CollectionTest(unittest.TestCase):
    def prepare(self, root):
        for name in ("venv/bin", "runs/t17/inputs", "inkling-lab-v3"):
            (root / name).mkdir(parents=True)
        (root / "venv/bin/python").symlink_to(sys.executable)
        (root / "runs/t17/inputs/ids.json").write_text(json.dumps([1] * 204800))
        (root / "inkling-lab-v3/env.sh").write_text(
            f"LAB='{root}'\nMODELS='{root / 'models'}'\nguard() {{ return 0; }}\n"
        )
        for name, script in (("astral", ASTRAL), ("nvidia-smi", SMI), ("nsys", NSYS)):
            runner = root / name
            runner.write_text(script)
            runner.chmod(0o755)
        return {**os.environ, "HOME": str(root), "OUT": str(root / "output"),
                "REP": "1", "LENS": "1000", "PATH": f"{root}{os.pathsep}{os.environ['PATH']}",
                "T53_FIXTURE_RUNNING": str(root / "running")}

    def collect(self, root, env, part, mode):
        env = {**env, "FIXTURE_MODE": mode}
        if part not in ("matrix", "kv8"):
            env.pop("T53_FIXTURE_RUNNING")
        return subprocess.run(
            ["bash", str(TOOLS / "t53.sh"), str(root / "astral"), str(root / "astral"), part],
            capture_output=True, text=True, env=env, timeout=30,
        )

    def test_prefill_requires_child_status_unique_requested_length_and_tokens(self):
        for mode in ("success", "bad-rc", "wrong-length", "duplicate", "missing"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                env = self.prepare(root)
                result = self.collect(root, env, "prefill", mode)
                output = root / "output"
                self.assertEqual(result.returncode == 0, mode == "success", result.stderr)
                statuses = (output / "STATUS").read_text()
                self.assertEqual(" DONE" in statuses, mode == "success", statuses)
                self.assertEqual(" FAILED" in statuses, mode != "success", statuses)
                rows = (output / "stages.tsv").read_text()
                self.assertIn("prefill_old_130944_1", rows)
                if mode == "bad-rc":
                    self.assertIn("prefill_cur_2048_1\t42\t0\tFAIL", rows)
                if mode == "success":
                    self.assertEqual(len((output / "prefill.txt").read_text().splitlines()), 6)
                else:
                    self.assertFalse((output / "prefill.txt").exists())

    def test_matrix_memory_belongs_to_live_inference_pid(self):
        for mode in ("success", "no-memory"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                env = self.prepare(root)
                result = self.collect(root, env, "matrix", mode)
                output = root / "output"
                self.assertEqual(result.returncode == 0, mode == "success", result.stderr)
                self.assertEqual(" DONE" in (output / "STATUS").read_text(), mode == "success")
                mem = (output / "m_cur_plain_1000_1.mem").read_text().splitlines()
                if mode == "success":
                    self.assertTrue(mem)
                    self.assertEqual(set(mem), {"1024"})
                    self.assertIn("sampled peak 1024 MiB", (output / "matrix.txt").read_text())
                else:
                    self.assertFalse(mem)
                    self.assertIn("m_cur_plain_1000_1-memory\t0\t1\tFAIL",
                                  (output / "stages.tsv").read_text())

    def test_kv8_supplement_alternates_both_formats(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            env = self.prepare(root)
            env["REP"] = "2"
            process = self.collect(root, env, "kv8", "success")
            output = root / "output"
            statuses = (output / "stages.tsv").read_text()
            self.assertEqual(process.returncode, 0, process.stderr + statuses)
            self.assertLess(statuses.index("plain_32768_f16_1"), statuses.index("plain_32768_kv8_1"))
            self.assertGreater(statuses.index("plain_32768_f16_2"), statuses.index("plain_32768_kv8_2"))
            self.assertIn("cache=f16", (output / "plain_32768_f16_1.log").read_text())
            self.assertIn("cache=1", (output / "df2_32768_kv8_1.log").read_text())
            self.assertEqual(len((output / "kv8.txt").read_text().splitlines()), 24)

    def test_prefill_supplement_validates_each_api_trace_and_subprocess(self):
        for mode, stage in (("success", ""), ("bad-profile", "pf_33768"),
                            ("bad-export", "pf_33768-export"), ("no-graphs", "pf_33768-api")):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                env = self.prepare(root)
                env.pop("T53_FIXTURE_RUNNING")
                latest = root / "runs/t53/LATEST"
                latest.parent.mkdir()
                latest.write_text(str(root / "does-not-exist"))
                process = subprocess.run(
                    ["bash", str(TOOLS / "t53_pf.sh"), str(root / "astral")],
                    env={**env, "FIXTURE_MODE": mode}, text=True, capture_output=True, timeout=20,
                )
                output = root / "output"
                statuses = (output / "stages.tsv").read_text()
                self.assertEqual(process.returncode == 0, mode == "success", process.stderr + statuses)
                self.assertEqual((output / "pf.txt").exists(), mode == "success")
                self.assertEqual("PF rc=0" in process.stdout, mode == "success")
                if stage:
                    self.assertTrue(any(line.startswith(stage + "\t") and line.endswith("\tFAIL")
                                        for line in statuses.splitlines()), statuses)
                else:
                    report = (output / "pf.txt").read_text()
                    self.assertEqual(report.count("unprofiled"), 3)
                    self.assertEqual(report.count("no kernel data: 1 graphs"), 3)
                    self.assertIn("capture + instantiate + destroy", report)

    def test_fill_runs_only_missing_dspark_cell_and_requires_full_wrapper(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            env = self.prepare(root)
            process = self.collect(root, env, "fill", "success")
            output = root / "output"
            self.assertEqual(process.returncode, 0, process.stderr + process.stdout)
            self.assertEqual(len((output / "fill.txt").read_text().splitlines()), 2)
            self.assertIn("cache=1", (output / "dsp_130944_cur_1.log").read_text())
            self.assertFalse((output / "p1000.ids").exists())
            env.pop("T53_FIXTURE_RUNNING")
            env["OUT"] = str(root / "wrapper")
            process = subprocess.run(
                ["bash", str(TOOLS / "t53_fill.sh"), str(root / "astral"), str(root / "astral")],
                env={**env, "FIXTURE_MODE": "success"}, text=True, capture_output=True, timeout=20,
            )
            self.assertNotEqual(process.returncode, 0)
            self.assertNotIn("FILL_DONE", process.stdout)
            self.assertFalse((root / "wrapper/fill.txt").exists())
            self.assertIn("t21_cur_1", (root / "wrapper/stages.tsv").read_text())

    def test_existing_output_directory_is_never_reused(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            env = self.prepare(root)
            (root / "output").mkdir()
            status = root / "output/STATUS"
            status.write_text("old evidence")
            result = self.collect(root, env, "prefill", "success")
            self.assertEqual(result.returncode, 2)
            self.assertIn("requires a new output directory", result.stderr)
            self.assertEqual(status.read_text(), "old evidence")


if __name__ == "__main__":
    unittest.main()
