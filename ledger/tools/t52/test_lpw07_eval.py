#!/usr/bin/env python3
"""CPU tests for lpw07_eval.py (verdict, gates, validity) on synthetic run directories. usage: python3 -IB test_lpw07_eval.py"""
import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("lpw07_eval", HERE / "lpw07_eval.py")
E = importlib.util.module_from_spec(spec)
spec.loader.exec_module(E)
E.cluster_ci = lambda d, g, n=400, seed=2: E3_ci(d, g, n, seed)
E3_ci = E.E3.cluster_ci
E.signflip_p = lambda d, n=400, seed=1: E.E3.signflip_p(d, n, seed)
FAM = ("code", "math", "struct", "retr")
N = E.N


def recs(scores, tok=0):
    out = []
    for k, s in enumerate(scores):
        f = FAM[k % 4]
        out.append({"problem_id": f"{f}-test-{k:04d}", "family": f, "group_id": f"g{k // 4}", "score": s, "prompt_ids_equal_engine": True,
                    "build_sha256": E.SEAL, "prompt_token_ids": [1], "output_token_ids": [k, tok]})
    return out


def wr(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))


def make(d, w3=(0.62, 0.62, 0.62), s3=(0.55, 0.55, 0.55), b3=0.55, gates_ok=True, gold_ok=True, rep_tok=0):
    d = Path(d)
    ev, tr = d / "ev", d / "tr"
    rate = {"B0": b3}
    for i, s in enumerate(E.SEEDS):
        rate[f"W31s{s}"], rate[f"S11s{s}"] = w3[i], s3[i]
    for m in E.MODELS:
        wr(ev / f"{m}_r1" / "scored_r1.jsonl", recs([1 if k < N // 2 else 0 for k in range(N)]))
        wr(ev / f"{m}_r3" / "scored_r3.jsonl", recs([1 if k < int(rate[m] * N) else 0 for k in range(N)]))
    rep = recs([1 if k < int(b3 * N) else 0 for k in range(N)], rep_tok)[:E.REP]
    wr(ev / "B0_rep_r3" / "scored_r3.jsonl", rep)
    (ev / "gates.txt").write_text("goldcheck: 288 code golds -> %s\nzero R1: 5 files, 0 differ\nzero R3: 5 files, %d differ\nt45 rc=0\nfidelity: x -> PASS\nvisible: y -> PASS\n"
                                  % ("PASS" if gold_ok else "FAIL", 0 if gates_ok else 2))
    for s in E.SEEDS:
        for a in E.ARMS:
            p = tr / f"{a}-s{s}" / "summary.json"
            p.parent.mkdir(parents=True, exist_ok=True)
            nll = {"dev_R1_traj": 0.5, "dev_R3_traj": 0.6}
            p.write_text(json.dumps({"fails": [], "steps_done": 98, "samples": 779, "tokens": 300000, "train_s": 3000, "dev_nll_before": nll, "dev_nll_after": nll}))
    return str(ev), str(tr)


class Eval(unittest.TestCase):
    def verdict(self, **kw):
        with tempfile.TemporaryDirectory() as d:
            ev, tr = make(d, **kw)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = E.summary(ev, tr)
            return rc, buf.getvalue().strip().splitlines()[-1]

    def test_confirmed_and_no_benefit(self):
        self.assertEqual(self.verdict(), (0, "LPW07 H1 verdict: CONFIRMED"))
        self.assertEqual(self.verdict(w3=(0.555, 0.555, 0.555))[1], "LPW07 H1 verdict: NO_BENEFIT")
        self.assertEqual(self.verdict(w3=(0.62, 0.62, 0.62), s3=(0.50, 0.50, 0.50), b3=0.63)[1], "LPW07 H1 verdict: NO_BENEFIT")

    def test_fail_and_invalid(self):
        self.assertEqual(self.verdict(gates_ok=False), (1, "LPW07 H1 verdict: FAIL"))
        self.assertEqual(self.verdict(gold_ok=False), (1, "LPW07 H1 verdict: FAIL"))
        self.assertEqual(self.verdict(rep_tok=9), (1, "LPW07 H1 verdict: FAIL"))
        with tempfile.TemporaryDirectory() as d:
            ev, tr = make(d)
            (Path(ev) / "W31s2_r3" / "scored_r3.jsonl").write_text("")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(E.summary(ev, tr), 1)
            self.assertTrue(buf.getvalue().strip().endswith("INVALID"))
        with tempfile.TemporaryDirectory() as d:
            ev, tr = make(d)
            rows = recs([0] * N)
            rows[5]["build_sha256"] = "0" * 64
            wr(Path(ev) / "S11s1_r1" / "scored_r1.jsonl", rows)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(E.summary(ev, tr), 1)
            self.assertIn("S11s1 R1", buf.getvalue())

    def test_pooled_effect(self):
        g = [f"g{k}" for k in range(12)]
        m, p, lo, hi, nz = E.effect([3] * 6 + [0] * 6, g, 3)
        self.assertAlmostEqual(m, 0.5)
        self.assertEqual(nz, 6)
        self.assertGreater(lo, 0)
        self.assertLess(p, 0.05)


if __name__ == "__main__":
    unittest.main(verbosity=1)
