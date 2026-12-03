#!/usr/bin/env python3
"""CPU tests for k22n_s1_sum.py on synthetic run directories. usage: python3 -IB test_k22n_s1.py"""
import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("k22n_s1_sum", HERE / "k22n_s1_sum.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)

BASE = (0.333, 5.413, 26.303)
GOOD = (0.320, 4.600, 23.900)   # 2048 -3.9%, 32768 -15.0%, 130944 -9.1%
M2 = (0.340, 5.600, 27.000)


def make(d, base=BASE, i8=GOOD, i8m2=M2, differ=(), cases=112, mma4i=2, t45=0, tok_i8m2="b" * 16, drop=False, dump_rc=0):
    o = Path(d)
    ident = []
    for md, n in (("f16", 4), ("kv8", 3)):
        ident += [f"{md} {a} rc={dump_rc if a == 'cand' else 0}" for a in ("base", "cand", "ref_i8", "cand_i8", "cand_i8m2")]
        ident += [f"ident {md} {p}: {n} files, {1 if p in differ else 0} differ" for p in S.PAIRS]
    (o / "ident.txt").write_text("\n".join(ident) + "\n")
    (o / "checks.txt").write_text(f"selftest rc=0 {cases} / {cases} cases passed\nmma4i cases {mma4i}\nt45 rc={t45}\n")
    rows = []
    for i in range(1, 6):
        for k, L in enumerate(S.LENGTHS):
            for arm, v, tok in (("base", base, "a" * 16), ("i8", i8, "b" * 16), ("i8m2", i8m2, tok_i8m2)):
                rows.append(f"{i} {arm} {L} rc=0 prompt {L} tok in {v[k] * (1 + 0.002 * (i - 3)):.4f} s tok={tok}")
    if drop:
        rows.pop()
    (o / "time.txt").write_text("\n".join(rows) + "\n")
    return o


class Verdict(unittest.TestCase):
    def v(self, **kw):
        with tempfile.TemporaryDirectory() as d:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = S.verdict(make(d, **kw))
            return rc, buf.getvalue().strip().splitlines()

    def test_keep(self):
        rc, out = self.v()
        self.assertEqual((rc, out[-1]), (0, "K22-N1 step 1 verdict: KEEP"))
        self.assertIn("covers them", out[-2])

    def test_keep_when_only_the_step0_reference_differs(self):
        rc, out = self.v(differ=("int8_ref",))
        self.assertEqual((rc, out[-1]), (0, "K22-N1 step 1 verdict: KEEP"))
        self.assertIn("judged on the candidate", out[-2])

    def test_no_benefit(self):
        self.assertEqual(self.v(i8=(0.320, 5.10, 23.9))[1][-1], "K22-N1 step 1 verdict: NO_BENEFIT")   # 32768 -5.8%
        self.assertEqual(self.v(i8=(0.320, 4.60, 25.5))[1][-1], "K22-N1 step 1 verdict: NO_BENEFIT")   # 130944 -3.1%
        self.assertEqual(self.v(i8=(0.360, 4.60, 23.9))[1][-1], "K22-N1 step 1 verdict: NO_BENEFIT")   # 2048 slower

    def test_fail(self):
        for kw in ({"differ": ("default",)}, {"differ": ("int8_mma2",)}, {"cases": 110}, {"mma4i": 1}, {"t45": 1}, {"tok_i8m2": "c" * 16}):
            rc, out = self.v(**kw)
            self.assertEqual((rc, out[-1]), (1, "K22-N1 step 1 verdict: FAIL"), kw)

    def test_invalid(self):
        rc, out = self.v(drop=True)
        self.assertEqual((rc, out[-1]), (1, "K22-N1 step 1 verdict: INVALID"))
        self.assertEqual(self.v(dump_rc=1)[1][-1], "K22-N1 step 1 verdict: INVALID")


if __name__ == "__main__":
    unittest.main(verbosity=1)
