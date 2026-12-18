"""Q4-09b comparator (tools/q4/q4_09b_cmp.py), kept-block side (v3.0.193): a QSA layer needs both kept files, legal;
pure Python, small synthetic rows (Q4_09B_ROW / Q4_09B_KB are test-only)."""
import array, json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

CMP = Path(__file__).resolve().parents[1] / "tools" / "q4" / "q4_09b_cmp.py"
ROW, N, KB = 8, 96, 4


def f32(path, vals):
    Path(path).write_bytes(array.array("f", vals).tobytes())


def kept(path, lists):
    a = array.array("I")
    for ids in lists:
        a.append(len(ids))
        a.extend(sorted(ids))
    Path(path).write_bytes(a.tobytes())


def legal():
    return [set(range((p + 1) // 4)) if (p + 1) // 4 <= KB else set(range(KB - 1)) | {(p + 1) // 4 - 1} for p in range(N)]


class Q409b(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        self.inp = [((i * 37) % 11) / 7.0 for i in range(N * ROW)]
        self.out = [x + 1.0 + ((i * 13) % 5) / 10.0 for i, x in enumerate(self.inp)]
        for l in (1, 3):
            f32(self.d / ("gpu.L%d.in.f32" % l), self.inp)
            f32(self.d / ("gpu.L%d.out.f32" % l), self.out)
            f32(self.d / ("ref.L%d.layer.f32" % l), [x + 1e-6 for x in self.out])
        kept(self.d / "gpu.L3.kept.u32", legal())
        kept(self.d / "ref.L3.kept.u32", legal())
        for name in ("gpu_r", "gpu_s", "gpu_old"):
            for e in ("in.f32", "out.f32", "kept.u32"):
                (self.d / ("%s.L3.%s" % (name, e))).write_bytes((self.d / ("gpu.L3.%s" % e)).read_bytes())

    def tearDown(self):
        self.tmp.cleanup()

    def run_cmp(self):
        env = dict(os.environ, Q4_09B_ROW=str(ROW), Q4_09B_KB=str(KB))
        r = subprocess.run([sys.executable, "-I", str(CMP), str(self.d), "1,3", "3"], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads((self.d / "cmp.json").read_text())

    def test_legal_pass(self):
        r = self.run_cmp()
        self.assertEqual(r["verdict"], "PASS", r)
        self.assertTrue(r["layers"]["3"]["g6"])
        self.assertNotIn("g6", r["layers"]["1"])

    def test_missing_kept_is_incomplete(self):
        (self.d / "ref.L3.kept.u32").unlink()
        r = self.run_cmp()
        self.assertEqual(r["verdict"], "INCOMPLETE", r)
        self.assertIsNone(r["layers"]["3"]["g6"])
        (self.d / "gpu.L3.kept.u32").unlink()
        self.assertEqual(self.run_cmp()["verdict"], "INCOMPLETE")

    def test_zero_counts_fail(self):
        kept(self.d / "gpu.L3.kept.u32", [set() for _ in range(N)])
        kept(self.d / "ref.L3.kept.u32", [set() for _ in range(N)])
        r = self.run_cmp()
        self.assertEqual(r["verdict"], "FAIL", r)
        self.assertFalse(r["layers"]["3"]["g6"])


if __name__ == "__main__":
    unittest.main()
