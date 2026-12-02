#!/usr/bin/env python3
"""CPU tests for lpw03_train.py plan (no torch). usage: python3 -IB test_lpw03_train.py"""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("lpw03_train", HERE / "lpw03_train.py")
T = importlib.util.module_from_spec(spec)
spec.loader.exec_module(T)


def gen(d, n=20, r1=100, r3=150, bad=None):
    d = Path(d)
    ids = [f"code-train-{i:04d}" for i in range(n)]
    for r, ln in ((1, r1), (3, r3)):
        rows = []
        for k, i in enumerate(ids):
            out = [200001] * (ln + k - 2) + [200010, 200006]
            fin = "stop"
            if bad == (r, i):
                out, fin = out[:-1], "length"
            rows.append(json.dumps({"problem_id": i, "prompt_token_ids": [1, 2, 3], "output_token_ids": out, "finish": fin, "truncated": fin != "stop"}))
        (d / f"scored_r{r}.jsonl").write_text("\n".join(rows) + "\n")
    (d / "pairing.json").write_text(json.dumps({"train_ids": ids, "dev_ids": []}))
    return ids


class Plan(unittest.TestCase):
    def test_budget_windows(self):
        with tempfile.TemporaryDirectory() as d:
            ids = gen(d)
            p = T.plan(d)
            r1 = sum(100 + k for k in range(20))
            self.assertEqual(p["budget_tokens"], r1)
            self.assertEqual(p["total_tokens"], {"R1": r1, "R3": r1 + 50 * 20})
            s11, w31 = p["arms"]["E-S11"], p["arms"]["E-W31"]
            self.assertEqual((s11["steps"], s11["samples"], s11["overshoot"]), (3, 20, 0))
            self.assertLess(w31["samples"], 20)
            self.assertGreaterEqual(w31["tokens"], r1)
            self.assertLess(w31["tokens"] - sum(len(w) for w in w31["windows"][-1:]) * 0, r1 + 8 * 200)
            self.assertEqual([i for w in s11["windows"] for i in w], p["order"])
            self.assertEqual(sorted(p["order"]), sorted(ids))
            self.assertEqual(w31["windows"][0], s11["windows"][0])

    def test_rejects_unstopped(self):
        with tempfile.TemporaryDirectory() as d:
            gen(d, bad=(3, "code-train-0003"))
            with self.assertRaises(SystemExit):
                T.plan(d)


if __name__ == "__main__":
    unittest.main(verbosity=1)
