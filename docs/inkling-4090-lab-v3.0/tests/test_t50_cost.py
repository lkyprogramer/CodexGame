"""CPU fixtures for T50's required nine-cell cost matrix."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1] / "tools/t50"
ASTRAL = """#!/usr/bin/env python3
import os
import sys
if sys.argv[1] == "selftest":
    print("ink_sample: success")
elif sys.argv[1] == "generate":
    mode = os.environ["T50_TEST_FAILURE"] if os.environ["ASTRAL_SAMPLE"] == "1.0,0.9,1" else ""
    print("tokens:", [42] * 256)
    timing = "prompt 1000 tok in 0.1 s; decode 255 tok at 144.5 tok/s"
    if mode == "bad_length":
        timing = timing.replace("decode 255", "decode 254")
    if mode != "missing":
        print(timing)
    if mode == "duplicate":
        print(timing)
    if mode == "bad_rc":
        sys.exit(42)
"""


class T50CostTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.ids = self.root / "ids.json"
        self.ids.write_text(json.dumps([3] * 201000))
        self.astral = self.root / "astral"
        self.astral.write_text(ASTRAL)
        self.astral.chmod(0o755)

    def test_required_cost_cells(self):
        for mode in ("", "missing", "bad_length", "duplicate", "bad_rc"):
            with self.subTest(mode=mode):
                out = self.root / ("good" if not mode else mode)
                out.mkdir()
                command = ["bash", str(TOOLS / "t50_cost.sh"), sys.executable,
                           str(self.astral), "model", str(self.ids), str(out)]
                result = subprocess.run(command, env={**os.environ, "T50_TEST_FAILURE": mode},
                                        text=True, capture_output=True, timeout=15)
                receipt = (out / "cost/stages.tsv").read_text().splitlines()[1:]
                self.assertEqual(len(receipt), 9)
                self.assertEqual(len(list((out / "cost").glob("[123].*.log"))), 9)
                self.assertEqual(result.returncode, bool(mode), result.stderr)
                self.assertEqual((out / "cost/summary.txt").exists(), not mode)
                if mode == "bad_rc":
                    self.assertIn("1\t1.0,0.9,1\t42\t0", receipt)
                elif mode:
                    self.assertIn("1\t1.0,0.9,1\t0\t1", receipt)

    def test_cost_failure_blocks_t50_done_through_main_entry(self):
        for directory in ("inkling-lab-v3", "src/astral/target/release", "venv/bin", "pkg/tools/t45",
                          "runs/w2", "runs/t17/inputs", "w2/t13"):
            (self.root / directory).mkdir(parents=True)
        (self.root / "inkling-lab-v3/env.sh").write_text(f'LAB="{self.root}"\nMODELS="{self.root}"\nguard() {{ return 0; }}\n')
        (self.root / "src/astral/target/release/astral").symlink_to(self.astral)
        (self.root / "venv/bin/python").symlink_to(sys.executable)
        (self.root / "runs/w2/LATEST").write_text(str(self.root / "w2"))
        (self.root / "runs/t17/inputs/ids.json").symlink_to(self.ids)
        for name in ("p00", "p05"):
            (self.root / f"w2/t13/{name}.ids").write_text("7 9\n")
        (self.root / "pkg/tools/t45/t45_sha.sh").write_text("exit 0\n")
        (self.root / "pkg/tools/t45/t45_tokens.py").touch()
        cargo = self.root / "cargo"
        cargo.write_text('#!/usr/bin/env bash\nif [[ "$1" == build ]]; then echo Finished; else echo "test result: ok"; fi\n')
        cargo.chmod(0o755)
        env = {**os.environ, "HOME": str(self.root), "T50_TEST_FAILURE": "bad_rc",
               "PATH": str(self.root) + os.pathsep + os.environ["PATH"]}
        result = subprocess.run(["bash", str(TOOLS / "t50.sh")], env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertNotIn("T50_DONE", result.stdout)
        output = Path((self.root / "runs/t50/LATEST").read_text().strip())
        self.assertIn("1\t1.0,0.9,1\t42\t0", (output / "cost/stages.tsv").read_text())
