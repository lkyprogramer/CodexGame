#!/usr/bin/env python3
"""CPU tests for n3l_s1_sum.py (synthetic run directories). usage: python3 -IB test_n3l.py"""
import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("n3l_s1_sum", Path(__file__).resolve().parent / "n3l_s1_sum.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)
BASE = (0.270, 4.410, 22.450, 52.000)


def make(d, h=(0.270, 4.410, 21.500, 49.000), cand=BASE, f16h=0, differ=0, cases=115, t45=True, drop=False,
         kv8h=((0.0040, 0.040, 0), (0.0055, 0.045, 0)), klrc=0):
    o = Path(d)
    ident = []
    for md, n in (("f16", 4), ("kv8", 3)):
        ident += [f"{md} base rc=0", f"{md} cand rc=0", f"{md} cand_h rc=0", f"ident {md} default: {n} files, {differ} differ",
                  f"ident {md} h: {n} files, {f16h if md == 'f16' else n} differ"]
    (o / "ident.txt").write_text("\n".join(ident) + "\n")
    (o / "checks.txt").write_text(f"selftest rc=0 {cases} / {cases} cases passed\nf16acc cases 0\n" + ("t45 rc=0\n" if t45 else "t45 rc=1\n"))
    lines = []
    for i in range(1, 6):
        for L, b, c, hh in zip((2048, 32768, 130944, 200704), BASE, cand, h):
            lines.append(f"{i} base {L} rc=0 prompt {L} tok in {b + 0.001 * i:.3f} s tok=aa")
            lines.append(f"{i} cand {L} rc=0 prompt {L} tok in {c + 0.001 * i:.3f} s tok=aa")
            if not (drop and i == 5 and L == 200704):
                lines.append(f"{i} h {L} rc=0 prompt {L} tok in {hh + 0.001 * i:.3f} s tok=aa")
    (o / "time.txt").write_text("\n".join(lines) + "\n")
    kl = []
    for (L, k8, nz), kh in zip(((8192, (0.00359, 0.0381, 0), (0.00231, 0.0319, 1)), (130944, (0.00492, 0.0428, 0), (0.00330, 0.0282, 1))), kv8h):
        kl.append(f"== L {L} (pair 0: f16 = kv8, pair 1: f16 = kv8h, pair 2: f16 = f16t1k)")
        for p, (m, q, f) in enumerate((k8, kh, nz)):
            kl.append(f"{p} x{L}.bin n 1023 mean {m} p99 {q} max 0.5 top1@0.5 1.0 flips@0.5 {f}")
    kl.append(f"kl rc={klrc}")
    (o / "kl.txt").write_text("\n".join(kl) + "\n")
    return str(o)


class Verdict(unittest.TestCase):
    def v(self, **kw):
        with tempfile.TemporaryDirectory() as d:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = S.verdict(make(d, **kw))
            return rc, buf.getvalue().strip().splitlines()[-1]

    def test_keep(self):
        self.assertEqual(self.v(), (0, "K22-N3L step 1 verdict: KEEP"))

    def test_no_benefit(self):
        self.assertEqual(self.v(h=(0.270, 4.410, 22.000, 49.000))[1], "K22-N3L step 1 verdict: NO_BENEFIT")   # 130944 -2.0%
        self.assertEqual(self.v(h=(0.270, 4.410, 21.500, 51.000))[1], "K22-N3L step 1 verdict: NO_BENEFIT")   # 200704 -1.9%
        self.assertEqual(self.v(cand=(0.270, 4.500, 22.450, 52.000))[1], "K22-N3L step 1 verdict: NO_BENEFIT")   # default slower

    def test_fail(self):
        self.assertEqual(self.v(f16h=1), (1, "K22-N3L step 1 verdict: FAIL"))   # the kv8 mode touched f16 K/V
        self.assertEqual(self.v(differ=1), (1, "K22-N3L step 1 verdict: FAIL"))
        self.assertEqual(self.v(cases=114), (1, "K22-N3L step 1 verdict: FAIL"))
        self.assertEqual(self.v(t45=False), (1, "K22-N3L step 1 verdict: FAIL"))
        self.assertEqual(self.v(kv8h=((0.0040, 0.040, 0), (0.0068, 0.045, 0))), (1, "K22-N3L step 1 verdict: FAIL"))   # > 2x noise mean
        self.assertEqual(self.v(kv8h=((0.0040, 0.040, 0), (0.0064, 0.045, 0))), (1, "K22-N3L step 1 verdict: FAIL"))   # > 1.25x kv8
        self.assertEqual(self.v(kv8h=((0.0040, 0.040, 0), (0.0055, 0.060, 0))), (1, "K22-N3L step 1 verdict: FAIL"))   # p99 > 2x noise
        self.assertEqual(self.v(kv8h=((0.0040, 0.040, 2), (0.0055, 0.045, 0))), (1, "K22-N3L step 1 verdict: FAIL"))   # flips

    def test_invalid(self):
        self.assertEqual(self.v(drop=True), (1, "K22-N3L step 1 verdict: INVALID"))
        self.assertEqual(self.v(klrc=1), (1, "K22-N3L step 1 verdict: INVALID"))


if __name__ == "__main__":
    unittest.main(verbosity=1)
