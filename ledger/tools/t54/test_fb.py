#!/usr/bin/env python3
"""CPU tests for fb_sum.py on synthetic run directories. usage: python3 -IB test_fb.py"""
import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("fb_sum", HERE / "fb_sum.py")
F = importlib.util.module_from_spec(spec)
spec.loader.exec_module(F)
C = json.loads((HERE / "fb_contract.json").read_text())
N = C["generate_tokens"]


def write(o, name, arm, rounds, toks=None, plain=N, rc="0"):
    g = Path(o) / "gen"
    g.mkdir(parents=True, exist_ok=True)
    toks = toks if toks is not None else list(range(N))
    (g / f"{name}_{arm}.rc").write_text(rc + "\n")
    (g / f"{name}_{arm}.txt").write_text(
        f"run 0: prefill 38 tok 9.1 ms; decode {N - 1} tok in 1.9 s = 270.0 tok/s; {len(rounds)} rounds, 3.4 tokens/round, acceptance 40.0% of 900 verified drafts\n"
        f"plain decode {N} tok at 160.0 tok/s; spec output equals plain greedy for the first {plain} / {N} tokens\n"
        "spec tokens: " + json.dumps(toks) + "\n")
    (g / f"{name}_{arm}.rounds.jsonl").write_text("".join(json.dumps({"pos": p, "k": k, "acc": a, "ms": 9.0}) + "\n" for p, k, a in rounds))


def make(o, engaged=True, greedy_same=True, sha=None, **kw):
    Path(o).mkdir(exist_ok=True)
    (Path(o) / "executable.sha256").write_text((sha or C["executable"]["sha256"]) + "  astral\n")
    base = [(38 + 4 * i, 7, 3) for i in range(120)]
    alt = base[:5] + [(58, 7, 4)] + base[6:]
    for k in C["cases"]:
        write(o, k["name"], "c1k0", base)
        if k["expect"] == "engaged":
            write(o, k["name"], "default", alt if engaged else base, **kw)
        else:
            write(o, k["name"], "default", base if greedy_same else alt, **kw)


class T(unittest.TestCase):
    def run_sum(self, **kw):
        with tempfile.TemporaryDirectory() as d:
            make(d, **kw)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = F.summary(C, d)
            return rc, buf.getvalue().strip().splitlines()[-1]

    def test_plan(self):
        p = F.plan(C)
        self.assertEqual(len(p), 2 * len(C["cases"]))
        self.assertEqual(p[0], "p00_s1 c1k0 p00 1,1,20261203 ASTRAL_DF2_C1K=0")
        self.assertEqual(p[1], "p00_s1 default p00 1,1,20261203")
        self.assertTrue(p[2].startswith("p06_s1 default p06 1,1,20261203"))
        self.assertTrue(any(x.startswith("lf32k_g c1k0 lf32k - ASTRAL_DF2_C1K=0") for x in p))
        self.assertIn("p10_s2 c1k0 p10 0.7,1,20261203 ASTRAL_DF2_C1K=0", p)

    def test_pass(self):
        self.assertEqual(self.run_sum(), (0, "T54-FB verdict: PASS"))

    def test_fail(self):
        self.assertEqual(self.run_sum(engaged=False)[1], "T54-FB verdict: FAIL")
        self.assertEqual(self.run_sum(greedy_same=False)[1], "T54-FB verdict: FAIL")
        self.assertEqual(self.run_sum(toks=[1] * N)[1], "T54-FB verdict: FAIL")
        self.assertEqual(self.run_sum(plain=500)[1], "T54-FB verdict: FAIL")
        self.assertEqual(self.run_sum(sha="0" * 64)[1], "T54-FB verdict: FAIL")

    def test_invalid(self):
        self.assertEqual(self.run_sum(rc="1"), (1, "T54-FB verdict: INVALID"))


if __name__ == "__main__":
    unittest.main(verbosity=1)
