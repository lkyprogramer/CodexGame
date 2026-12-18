#!/usr/bin/env python3
"""CPU tests for n2_s1_sum.py (synthetic run directories). usage: python3 -IB test_n2_s1.py"""
import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("n2_s1_sum", Path(__file__).resolve().parent / "n2_s1_sum.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)
BASE = (0.300, 4.900, 24.500)


def make(d, cand=BASE, h=(0.290, 4.300, 22.500), differ=0, cases=114, f16acc=2, t45=True, drop=False, tok_h="bb", dump_rc=0):
    o = Path(d)
    ident = []
    for md, n in (("f16", 4), ("kv8", 3)):
        ident += [f"{md} base rc={dump_rc}", f"{md} cand rc=0", f"{md} cand_h rc=0",
                  f"ident {md} default: {n} files, {differ} differ", f"ident {md} h: {n} files, {n} differ"]
        ident += [f"hdiff {md}_{i}.f32: 201088 floats, largest |difference| 0.08, argmax equal True" for i in range(n)]
    (o / "ident.txt").write_text("\n".join(ident) + "\n")
    (o / "checks.txt").write_text(f"selftest rc=0 {cases} / {cases} cases passed\nf16acc cases {f16acc}\n" + ("t45 rc=0\n" if t45 else "t45 rc=1\n"))
    lines = []
    for i in range(1, 6):
        for L, b, c, hh in zip((2048, 32768, 130944), BASE, cand, h):
            lines.append(f"{i} base {L} rc=0 prompt {L} tok in {b + 0.001 * i:.3f} s tok=aa")
            lines.append(f"{i} cand {L} rc=0 prompt {L} tok in {c + 0.001 * i:.3f} s tok=aa")
            if not (drop and i == 5 and L == 2048):
                lines.append(f"{i} h {L} rc=0 prompt {L} tok in {hh + 0.001 * i:.3f} s tok={tok_h}")
    (o / "time.txt").write_text("\n".join(lines) + "\n")
    return str(o)


class Verdict(unittest.TestCase):
    def v(self, **kw):
        with tempfile.TemporaryDirectory() as d:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = S.verdict(make(d, **kw))
            return rc, buf.getvalue().strip().splitlines()[-1]

    def test_keep(self):
        self.assertEqual(self.v(), (0, "K22-N2 step 1 verdict: KEEP"))
        self.assertEqual(self.v(tok_h="aa"), (0, "K22-N2 step 1 verdict: KEEP"))

    def test_no_benefit(self):
        self.assertEqual(self.v(h=(0.290, 4.600, 22.500))[1], "K22-N2 step 1 verdict: NO_BENEFIT")   # 32768 only -6%
        self.assertEqual(self.v(h=(0.290, 4.300, 23.800))[1], "K22-N2 step 1 verdict: NO_BENEFIT")   # 130944 only -3%
        self.assertEqual(self.v(h=(0.320, 4.300, 22.500))[1], "K22-N2 step 1 verdict: NO_BENEFIT")   # 2048 slower
        self.assertEqual(self.v(cand=(0.300, 5.100, 24.500))[1], "K22-N2 step 1 verdict: NO_BENEFIT")   # default path slower

    def test_fail(self):
        self.assertEqual(self.v(differ=1), (1, "K22-N2 step 1 verdict: FAIL"))
        self.assertEqual(self.v(cases=112), (1, "K22-N2 step 1 verdict: FAIL"))
        self.assertEqual(self.v(f16acc=1), (1, "K22-N2 step 1 verdict: FAIL"))
        self.assertEqual(self.v(t45=False), (1, "K22-N2 step 1 verdict: FAIL"))

    def test_invalid(self):
        self.assertEqual(self.v(drop=True), (1, "K22-N2 step 1 verdict: INVALID"))
        self.assertEqual(self.v(dump_rc=1), (1, "K22-N2 step 1 verdict: INVALID"))


if __name__ == "__main__":
    unittest.main(verbosity=1)
