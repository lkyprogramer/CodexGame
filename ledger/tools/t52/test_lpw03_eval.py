#!/usr/bin/env python3
"""CPU tests for lpw03_eval.py (statistics, visibility, verdict) on synthetic run directories. usage: python3 -IB test_lpw03_eval.py"""
import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("lpw03_eval", HERE / "lpw03_eval.py")
E = importlib.util.module_from_spec(spec)
spec.loader.exec_module(E)
FAM = ("code", "math", "struct", "retr")


def recs(scores, tok=0):
    out = []
    for k, s in enumerate(scores):
        f = FAM[k % 4]
        out.append({"problem_id": f"{f}-screen-{k:04d}", "family": f, "group_id": f"g{k // 2}", "score": s, "prompt_ids_equal_engine": True,
                    "prompt_token_ids": [1], "output_token_ids": [k, tok]})
    return out


def wr(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))


def make(d, w3=0.62, s3=0.55, b3=0.55, gates_ok=True, rep_tok=0):
    d = Path(d)
    ev, tr = d / "ev", d / "tr"
    n = 256
    base = {a: {1: [1 if k < int(0.5 * n) else 0 for k in range(n)]} for a in ("B0", "S11", "W31")}
    for a, rate in (("B0", b3), ("S11", s3), ("W31", w3)):
        base[a][3] = [1 if k < int(rate * n) else 0 for k in range(n)]
    for a in base:
        for r in (1, 3):
            wr(ev / f"{a}_r{r}" / f"scored_r{r}.jsonl", recs(base[a][r]))
    rep = [x for x in recs(base["B0"][3]) if int(x["problem_id"][-4:]) < 32]
    for x in rep:
        x["output_token_ids"] = [int(x["problem_id"][-4:]), rep_tok]
    wr(ev / "B0_rep_r3" / "scored_r3.jsonl", rep)
    (ev / "gates.txt").write_text("zero R1: 5 files, 0 differ\nzero R3: 5 files, %d differ\nt45 rc=0\nfidelity: x -> PASS\nvisible: y -> PASS\n" % (0 if gates_ok else 2))
    for arm in ("E-S11", "E-W31"):
        p = tr / arm / "summary.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        nll = {"dev_R1_traj": 0.5, "dev_R3_traj": 0.6}
        p.write_text(json.dumps({"fails": [], "steps_done": 90, "samples": 720, "tokens": 400000, "budget_tokens": 400000, "train_s": 3000, "dev_nll_before": nll, "dev_nll_after": nll}))
    return str(ev), str(tr)


class Eval(unittest.TestCase):
    def verdict(self, **kw):
        with tempfile.TemporaryDirectory() as d:
            ev, tr = make(d, **kw)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = E.summary(ev, tr)
            return rc, buf.getvalue().strip().splitlines()[-1]

    def test_signal_and_no_benefit(self):
        self.assertEqual(self.verdict(), (0, "LPW03 screen verdict: SIGNAL"))
        self.assertEqual(self.verdict(w3=0.56)[1], "LPW03 screen verdict: NO_BENEFIT")
        self.assertEqual(self.verdict(w3=0.60, s3=0.50, b3=0.61)[1], "LPW03 screen verdict: NO_BENEFIT")

    def test_fail_and_invalid(self):
        self.assertEqual(self.verdict(gates_ok=False), (1, "LPW03 screen verdict: FAIL"))
        self.assertEqual(self.verdict(rep_tok=9), (1, "LPW03 screen verdict: FAIL"))
        with tempfile.TemporaryDirectory() as d:
            ev, tr = make(d)
            (Path(ev) / "W31_r3" / "scored_r3.jsonl").write_text("")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(E.summary(ev, tr), 1)
            self.assertTrue(buf.getvalue().strip().endswith("INVALID"))

    def test_stats(self):
        self.assertLess(E.signflip_p([1] * 20, n=2000), 0.01)
        self.assertGreater(E.signflip_p([1, -1] * 10, n=2000), 0.3)
        lo, hi = E.cluster_ci([1, 1, 0, 0, 1, 1, 0, 0], ["a", "a", "b", "b", "c", "c", "d", "d"], n=2000)
        self.assertLessEqual(lo, 0.5)
        self.assertGreaterEqual(hi, 0.5)

    def test_visible(self):
        with tempfile.TemporaryDirectory() as d:
            d1, d0 = Path(d) / "d1.jsonl", Path(d) / "d0.jsonl"
            rows = recs([1] * 16)
            wr(d0, rows)
            wr(d1, rows)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(E.visible(d1, d0), 1)
                rows[3] = dict(rows[3], output_token_ids=[7, 7])
                wr(d1, rows)
                self.assertEqual(E.visible(d1, d0), 0)


if __name__ == "__main__":
    unittest.main(verbosity=1)
