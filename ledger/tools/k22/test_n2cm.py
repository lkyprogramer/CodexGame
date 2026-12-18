#!/usr/bin/env python3
"""CPU tests for n2cm_sum.py (synthetic run directories). usage: python3 -IB test_n2cm.py"""
import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("n2cm_sum", Path(__file__).resolve().parent / "n2cm_sum.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)


def make(d, differ=None, cases=117, f16acc=2, t45=True, dv=((0.0030, 0.030, 0), (0.0040, 0.035, 1)), klrc=0, drop=False, tok_flip=None):
    differ = differ or {}
    o = Path(d)
    lines = []
    for mode, n in (("f16", 4), ("kv8", 3)):
        lines += [f"{mode} {a} rc=0" for a in ("base", "hold", "flip", "flip0")]
        for p in (("carry", "default", "optout") if mode == "f16" else ("default", "optout")):
            lines.append(f"ident {mode} {p}: {n} files, {differ.get((mode, p), 0)} differ")
    (o / "ident.txt").write_text("\n".join(lines) + "\n")
    (o / "checks.txt").write_text(f"selftest rc=0 {cases} / {cases} cases passed\nf16acc cases {f16acc}\n" + ("t45 rc=0\n" if t45 else "t45 rc=1\n"))
    kl = []
    for L, (m, q, f), (nm, nq, nf) in zip((8192, 130944), dv, ((0.0023, 0.022, 0), (0.0029, 0.023, 1))):
        kl += [f"== L {L} (pair 0: f32acc = dflt, pair 1: f32acc = noise)", f"0 dflt{L}.bin n 1023 mean {m} p99 {q} max 0.3 top1@0.5 1.0 flips@0.5 {f}",
               f"1 noise{L}.bin n 1023 mean {nm} p99 {nq} max 0.3 top1@0.5 1.0 flips@0.5 {nf}"]
    kl.append(f"kl rc={klrc}")
    (o / "kl.txt").write_text("\n".join(kl) + "\n")
    t = []
    for i in range(1, 4):
        for L, b, f in ((2048, 0.265, 0.255), (32768, 4.418, 4.230), (130944, 21.487, 20.700), (200704, 37.645, 36.500)):
            t.append(f"{i} base {L} rc=0 prompt {L} tok in {b:.3f} s tok=aa")
            if not (drop and i == 3 and L == 200704):
                t.append(f"{i} flip {L} rc=0 prompt {L} tok in {f:.3f} s tok={tok_flip if (tok_flip and i == 2) else 'aa'}")
    (o / "time.txt").write_text("\n".join(t) + "\n")
    return str(o)


class Verdict(unittest.TestCase):
    def v(self, **kw):
        with tempfile.TemporaryDirectory() as d:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = S.verdict(make(d, **kw))
            return rc, buf.getvalue().strip().splitlines()[-1]

    def test_pass(self):
        self.assertEqual(self.v(), (0, "K22-N2c merge check verdict: PASS"))

    def test_fail(self):
        self.assertEqual(self.v(differ={("f16", "carry"): 1})[1], "K22-N2c merge check verdict: FAIL")
        self.assertEqual(self.v(differ={("kv8", "optout"): 1})[1], "K22-N2c merge check verdict: FAIL")
        self.assertEqual(self.v(cases=115)[1], "K22-N2c merge check verdict: FAIL")
        self.assertEqual(self.v(f16acc=0)[1], "K22-N2c merge check verdict: FAIL")
        self.assertEqual(self.v(t45=False)[1], "K22-N2c merge check verdict: FAIL")
        self.assertEqual(self.v(dv=((0.0030, 0.030, 0), (0.0060, 0.035, 1)))[1], "K22-N2c merge check verdict: FAIL")   # mean > 2x noise
        self.assertEqual(self.v(dv=((0.0030, 0.050, 0), (0.0040, 0.035, 1)))[1], "K22-N2c merge check verdict: FAIL")   # p99 > 2x noise
        self.assertEqual(self.v(dv=((0.0030, 0.030, 2), (0.0040, 0.035, 1)))[1], "K22-N2c merge check verdict: FAIL")   # flips
        self.assertEqual(self.v(tok_flip="bb")[1], "K22-N2c merge check verdict: FAIL")

    def test_invalid(self):
        self.assertEqual(self.v(klrc=1), (1, "K22-N2c merge check verdict: INVALID"))
        self.assertEqual(self.v(drop=True), (1, "K22-N2c merge check verdict: INVALID"))


if __name__ == "__main__":
    unittest.main(verbosity=1)
