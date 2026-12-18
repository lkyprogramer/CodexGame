import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SUM = Path(__file__).resolve().parents[1] / "tools" / "k24" / "k24_sum.py"


def matrix(times=None, drop=None, extra=None, marker=None, tok=None):
    lines = []
    for r in (1, 2, 3):
        for L in (32768, 130944, 200704):
            for a in ("off", "on"):
                if drop == (L, a, r):
                    continue
                t = (times or {}).get((L, a, r), 10.0 + r * 0.001 if a == "off" else 9.0 + r * 0.001)
                m = (marker or {}).get((L, a, r), 1 if a == "on" else 0)
                h = (tok or {}).get((L, a, r), "abc")
                lines.append(f"{r} {a} {L} rc=0 prompt {L} tok in {t:.3f} s marker={m} tok={h}\n")
    return "".join(lines) + (extra or "")


class K24Sum(unittest.TestCase):
    def run_sum(self, text):
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
            f.write(text)
        try:
            return subprocess.run([sys.executable, "-I", "-B", str(SUM), f.name], capture_output=True, text=True)
        finally:
            Path(f.name).unlink()

    def test_full_matrix_keep(self):
        r = self.run_sum(matrix())
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("time gate: KEEP", r.stdout)

    def test_within_noise(self):
        r = self.run_sum(matrix(times={(200704, "on", 1): 11.0}))
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("NO_BENEFIT", r.stdout)

    def test_single_pair_rejected(self):
        one = "".join(matrix().splitlines(keepends=True)[:2])
        r = self.run_sum(one)
        self.assertEqual(r.returncode, 2)
        self.assertIn("matrix incomplete", r.stderr)

    def test_missing_cell_rejected(self):
        self.assertEqual(self.run_sum(matrix(drop=(130944, "on", 2))).returncode, 2)

    def test_duplicate_rejected(self):
        dup = "1 off 32768 rc=0 prompt 32768 tok in 10.001 s marker=0 tok=abc\n"
        self.assertEqual(self.run_sum(matrix(extra=dup)).returncode, 2)

    def test_marker_and_tokens_checked(self):
        self.assertEqual(self.run_sum(matrix(marker={(32768, "on", 1): 0})).returncode, 2)
        self.assertEqual(self.run_sum(matrix(tok={(200704, "on", 3): "def"})).returncode, 2)

    def test_nonzero_rc_rejected(self):
        bad = matrix().replace("1 off 32768 rc=0", "1 off 32768 rc=124", 1)
        self.assertEqual(self.run_sum(bad).returncode, 2)


if __name__ == "__main__":
    unittest.main()
