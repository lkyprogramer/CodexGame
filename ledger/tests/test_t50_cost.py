"""CPU fixtures for T50's required nine-cell cost matrix."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
ASTRAL = """#!/usr/bin/env python3
import json
import os
from pathlib import Path
import sys
if sys.argv[1] == "selftest":
    print("ink_sample: success")
elif sys.argv[1] == "spec-generate":
    k, budget = map(int, sys.argv[4:6])
    prompt_len = len(Path(sys.argv[6][1:]).read_text().split())
    value = 43 if os.environ.get("ASTRAL_SAMPLE", "").endswith(",43") else 42
    print("spec tokens:", [value] * budget)
    print("plain tokens:", [value] * budget)
    print("mocked spec budget", budget)
    if "ASTRAL_SPEC_LOG" in os.environ:
        with open(os.environ["ASTRAL_SPEC_LOG"], "w") as f:
            for pos in range(prompt_len, prompt_len + budget - 1):
                print(json.dumps(dict(pos=pos, k=k, acc=0, ms=0.5)), file=f)
elif sys.argv[1] == "dump-verify-logits":
    print("mocked verify binary reached")
    sys.exit(42)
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
                command = ["bash", str(TOOLS / "t50/t50_cost.sh"), sys.executable,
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

    def mock_lab(self):
        for directory in ("inkling-lab-v3", "venv/bin", "pkg/tools/t45", "runs/w2", "runs/t17/inputs", "w2/t13"):
            (self.root / directory).mkdir(parents=True)
        (self.root / "inkling-lab-v3/env.sh").write_text(f'LAB="{self.root}"\nMODELS="{self.root}"\nguard() {{ return 0; }}\n')
        (self.root / "venv/bin/python").symlink_to(sys.executable)
        (self.root / "runs/w2/LATEST").write_text(str(self.root / "w2"))
        (self.root / "runs/t17/inputs/ids.json").symlink_to(self.ids)
        for name in ("p00", "p05", "p10"):
            (self.root / f"w2/t13/{name}.ids").write_text("7 9\n")
        # The package is older than the candidate scripts.
        (self.root / "pkg/tools/t45/t45_sha.sh").write_text("exit 97\n")
        (self.root / "pkg/tools/t45/t45_tokens.py").write_text("raise SystemExit(97)\n")
        return {**os.environ, "HOME": str(self.root), "T50_TEST_FAILURE": "",
                "PATH": str(self.root) + os.pathsep + os.environ["PATH"]}

    def test_cost_failure_blocks_t50_done_through_main_entry(self):
        env = self.mock_lab()
        shared = self.root / "src/astral/target/release"
        shared.mkdir(parents=True)
        (shared / "astral").symlink_to(self.astral)
        cargo = self.root / "cargo"
        cargo.write_text('#!/usr/bin/env bash\nif [[ "$1" == build ]]; then echo Finished; else echo "test result: ok"; fi\n')
        cargo.chmod(0o755)
        env["T50_TEST_FAILURE"] = "bad_rc"
        result = subprocess.run(["bash", str(TOOLS / "t50/t50.sh")], env=env, capture_output=True, text=True, timeout=25)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertNotIn("T50_DONE", result.stdout)
        output = Path((self.root / "runs/t50/LATEST").read_text().strip())
        self.assertIn("1\t1.0,0.9,1\t42\t0", (output / "cost/stages.tsv").read_text())

    def test_prebuilt_t50_uses_local_tools_and_never_touches_shared_latest(self):
        env = self.mock_lab()
        # Break the old inputs so an accidental shared fallback cannot pass.
        (self.root / "runs/w2/LATEST").write_text("/missing-shared-run")
        frozen = self.root / "frozen inputs"
        frozen.mkdir()
        for name in ("p00", "p05", "p10"):
            (frozen / f"{name}.ids").write_text("7 9 11\n")
        for name in ("t45", "t50"):
            latest = self.root / f"runs/{name}/LATEST"
            latest.parent.mkdir()
            latest.write_text("operator-owned\n")
        for name in ("cargo", "git"):
            command = self.root / name
            command.write_text('#!/bin/sh\ntouch "$HOME/shared-tool-called"\nexit 97\n')
            command.chmod(0o755)
        results = self.root / "isolated runs"
        env.update(ASTRAL_T45_CANDIDATE=str(self.astral), ASTRAL_NUMERIC_PROMPT_DIR=str(frozen),
                   ASTRAL_NUMERIC_RUN_ROOT=str(results))
        run = subprocess.run(["bash", str(TOOLS / "t50/t50.sh")], env=env, capture_output=True, text=True, timeout=25)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("T50_DONE", run.stdout)
        self.assertFalse((self.root / "shared-tool-called").exists())
        digest = hashlib.sha256(self.astral.read_bytes()).hexdigest()
        for name in ("t45", "t50"):
            self.assertEqual((self.root / f"runs/{name}/LATEST").read_text(), "operator-owned\n")
            self.assertFalse((results / name / "LATEST").exists())
            out, = (results / name).iterdir()
            self.assertEqual((out / "p00.ids").read_text(), "7 9 11\n")
            self.assertIn(digest, (out / "identity.txt").read_text())
            self.assertNotIn("Shared checkout", (out / "identity.txt").read_text())

    def test_t45_verify_finds_local_judge_before_candidate_launch(self):
        env = self.mock_lab()
        model = self.root / "unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"
        model.parent.mkdir(parents=True)
        model.touch()
        archive = TOOLS / "t20/results/bseq/ref.json"
        fixture = self.root / "fixture"
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        subprocess.run([sys.executable, str(TOOLS / "t45/t45_freeze.py"), str(archive), str(fixture),
                        "--kind", "archive-b", "--k", "7", "--sha256", digest], check=True, capture_output=True)
        results = self.root / "isolated"
        env.update(ASTRAL_T45_CANDIDATE=str(self.astral), ASTRAL_NUMERIC_RUN_ROOT=str(results))
        run = subprocess.run(["bash", str(TOOLS / "t45/t45_verify.sh"), str(fixture), str(self.root), str(self.astral)],
                             env=env, capture_output=True, text=True, timeout=15)
        self.assertEqual(run.returncode, 42, run.stdout + run.stderr)
        out, = (results / "t45").iterdir()
        self.assertTrue((out / "rule.json").is_file())
        self.assertIn("mocked verify binary reached", (out / "verify.log").read_text())
        self.assertFalse((self.root / "runs/t45").exists())
