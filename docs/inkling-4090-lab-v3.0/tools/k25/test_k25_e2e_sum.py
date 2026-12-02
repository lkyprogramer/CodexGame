"""Tests for k25_e2e_sum.py v2: the real run passes; forged or incomplete receipts are rejected. python3 -I -m unittest."""
import hashlib, os, re, shutil, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SUM = os.path.join(HERE, "k25_e2e_sum.py")
RUN = os.path.join(HERE, "results", "e2e_20261202T043439Z")


def judge(d):
    p = subprocess.run([sys.executable, "-I", SUM, d], capture_output=True, text=True)
    return p.returncode, p.stdout


class Sum(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.d = os.path.join(self.tmp, "run")
        shutil.copytree(RUN, self.d)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def rd(self, name):
        with open(os.path.join(self.d, name)) as f:
            return f.read()

    def wr(self, name, s):
        with open(os.path.join(self.d, name), "w") as f:
            f.write(s)

    def rw(self, name, fn):
        self.wr(name, fn(self.rd(name)))

    def rejected(self):
        rc, out = judge(self.d)
        self.assertEqual(rc, 1, out)
        self.assertIn("verdict: INVALID", out)
        return out

    def test_real_run_keeps(self):
        rc, out = judge(self.d)
        self.assertEqual(rc, 0, out)
        self.assertIn("receipts: VALID", out)
        self.assertIn("verdict: KEEP", out)

    def test_review_forgery(self):  # round 1 three times, 0 decoded tokens, one t45 line four times
        r1 = [l.replace("decode 1023 tok", "decode 0 tok") for l in self.rd("req.txt").splitlines(True) if l.startswith("1 ")]
        self.wr("req.txt", "".join(r1 * 3))
        d1 = [l for l in self.rd("ident.txt").splitlines(True) if l.startswith("diff f16 p=1016")][0]
        self.wr("ident.txt", d1 * 4)
        self.rejected()

    def test_duplicate_rounds(self):
        r1 = [l for l in self.rd("req.txt").splitlines(True) if l.startswith("1 ")]
        self.wr("req.txt", "".join(r1 * 3))
        self.assertIn("expected exactly", self.rejected())

    def test_zero_decode(self):
        self.rw("req.txt", lambda s: s.replace("decode 1023 tok", "decode 0 tok", 1))
        self.rejected()

    def test_missing_t45_case(self):
        self.rw("ident.txt", lambda s: "".join(l for l in s.splitlines(True) if "kv8" not in l))
        self.assertIn("expected each", self.rejected())

    def test_t45_line_copied_to_another_case(self):
        self.rw("ident.txt", lambda s: s.replace("diff f16 p=65528", "diff f16 p=1016"))
        self.rejected()

    def test_speed_edited_in_summary_only(self):
        self.rw("req.txt", lambda s: s.replace("at 147.0 tok/s", "at 149.0 tok/s", 1))
        self.assertIn("does not match", self.rejected())

    def test_raw_log_copied_across_cells(self):
        a, b = "gen_1024_1024_off_1.log", "gen_1024_1024_off_2.log"
        shutil.copy(os.path.join(self.d, b), os.path.join(self.d, a))
        body = self.rd(b)
        timing = re.search(r"prompt \d+ tok in [\d.]+ s; decode \d+ tok at [\d.]+ tok/s", body)[0]
        self.rw("req.txt", lambda s: re.sub(r"^1 off 1024 1024 rc=0 prompt .*? tok/s", "1 off 1024 1024 rc=0 " + timing, s, count=1, flags=re.M))
        self.assertIn("identical", self.rejected())

    def test_truncated_tokens_with_matching_hash(self):
        lines = self.rd("gen_1024_1024_on_1.log").splitlines(True)
        i = next(k for k, l in enumerate(lines) if l.startswith("tokens:"))
        lines[i] = "tokens: [1, 2, 3]\n"
        self.wr("gen_1024_1024_on_1.log", "".join(lines))
        h = hashlib.sha256(lines[i].encode()).hexdigest()[:16]
        self.rw("req.txt", lambda s: re.sub(r"^(1 on 1024 1024 .*tok=)\w+", lambda m: m[1] + h, s, count=1, flags=re.M))
        self.rejected()

    def test_wrong_arm_order(self):
        rows = self.rd("req.txt").splitlines(True)
        rows[4], rows[5] = rows[5], rows[4]  # round 2 must start with on
        self.wr("req.txt", "".join(rows))
        self.rejected()

    def test_missing_raw_t45(self):
        os.remove(os.path.join(self.d, "t45_kv8_130936.txt"))
        self.assertIn("raw file missing", self.rejected())


if __name__ == "__main__":
    unittest.main()
