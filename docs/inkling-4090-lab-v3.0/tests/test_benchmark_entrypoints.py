"""Verify standalone benchmark launchers propagate subprocess failure on CPU."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1] / "tools"


class BenchmarkEntrypointTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "inkling-lab-v3").mkdir()
        (self.root / "inkling-lab-v3/env.sh").write_text(
            f'LAB="{self.root}"\nMODELS="$LAB/models"\n'
            'CUDA_HOME="$LAB/cuda"\nNVCC="$CUDA_HOME/bin/nvcc"\nguard() { return 0; }\n'
        )
        self.env = {**os.environ, "HOME": str(self.root), "PATH": f"{self.root}{os.pathsep}{os.environ['PATH']}"}

    def executable(self, name, content):
        script = self.root / name
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text(content)
        script.chmod(0o755)

    def test_t21_standalone_stream_failure_does_not_pass(self):
        for directory in ("venv/bin", "src/astral", "src/llama.cpp", "runs/t14", "runs/t17/inputs"):
            (self.root / directory).mkdir(parents=True, exist_ok=True)
        (self.root / "venv/bin/python").symlink_to(sys.executable)
        (self.root / "src/llama.cpp/code.py").write_text("print(1)\n")
        (self.root / "runs/t14/LATEST").write_text(str(self.root))
        (self.root / "ids.json").write_text(json.dumps([
            {"set": corpus, "case": i, "ids": [5, 6]} for corpus in ("a", "b") for i in range(16)
        ]))
        self.executable("git", '#!/bin/bash\ncase "$3" in ls-files) echo code.py;; rev-parse) echo mock-head;; esac\n')
        self.executable("curl", "#!/bin/bash\nexit 0\n")
        self.executable("sleep", "#!/bin/bash\nexit 0\n")
        self.executable("astral", "#!/bin/bash\nexec /bin/sleep 100\n")
        self.executable("stream.py", "#!/usr/bin/env python3\nraise SystemExit(42)\n")
        ids = json.dumps([7] * 16384)
        (self.root / "runs/t17/inputs/ids.json").write_text(ids)
        self.executable("src/llama.cpp/build/bin/llama-tokenize", f"#!/bin/bash\nprintf '%s\\n' '{ids}'\n")
        env = {**self.env, "STREAM_BENCH": str(self.root / "stream.py"), "AST": str(self.root / "astral"),
               "OUTROOT": str(self.root / "result"), "CONFIGS": "burst", "REPS": "1"}
        run = subprocess.run(["bash", str(TOOLS / "t21/t21_cost.sh")], env=env, capture_output=True, text=True, timeout=10)
        self.assertEqual(run.returncode, 1, run.stderr + run.stdout)
        self.assertIn("burst rc=42", run.stdout)

    def test_t53_build_cargo_failure_preserves_existing_control_binary(self):
        output = self.root / "runs/t53"
        output.mkdir(parents=True)
        original = output / "astral-6ae0d2b"
        original.write_text("existing comparator")
        archive = self.root / "input.tgz"
        subprocess.run(["tar", "-czf", str(archive), "--files-from", "/dev/null"], check=True)
        self.executable("cargo", "#!/bin/bash\necho compile-error\nexit 42\n")
        result = subprocess.run(["bash", str(TOOLS / "t53/t53_build.sh"), str(archive)], env=self.env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 42, result.stdout + result.stderr)
        self.assertEqual(original.read_text(), "existing comparator")
        log, = (self.root / "scratch").glob("t53_old.*/build.log")
        self.assertIn("compile-error", log.read_text())
