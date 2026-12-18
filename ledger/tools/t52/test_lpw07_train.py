#!/usr/bin/env python3
"""CPU tests for lpw07_train.py plan and learning-rate clock (no torch). usage: python3 -IB test_lpw07_train.py"""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("lpw07_train", HERE / "lpw07_train.py")
T = importlib.util.module_from_spec(spec)
spec.loader.exec_module(T)


def gen(d, n=21, bad=None):
    d = Path(d)
    ids = [f"code-train-{i:04d}" for i in range(n)]
    for r, ln in ((1, 100), (3, 150)):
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
    def test_matched_epoch(self):
        with tempfile.TemporaryDirectory() as d:
            ids = gen(d)
            p = T.plan(d, 1)
            self.assertEqual(sorted(p["order"]), sorted(ids))
            self.assertEqual([i for w in p["windows"] for i in w], p["order"])
            self.assertEqual(p["steps"], 3)
            self.assertEqual([len(w) for w in p["windows"]], [8, 8, 5])
            self.assertEqual(p["tokens"], {"S11": sum(100 + k for k in range(21)), "W31": sum(150 + k for k in range(21))})
            self.assertEqual(T.plan(d, 1)["order"], p["order"])
            self.assertNotEqual(T.plan(d, 2)["order"], p["order"])
            self.assertEqual(p["torch_seed"], T.SEEDS[1])

    def test_rejects(self):
        with tempfile.TemporaryDirectory() as d:
            gen(d, bad=(1, "code-train-0003"))
            with self.assertRaises(SystemExit):
                T.plan(d, 1)
        with tempfile.TemporaryDirectory() as d:
            gen(d)
            with self.assertRaises(SystemExit):
                T.plan(d, 4)

    def test_lr_clock(self):
        steps = 98
        lrs = [T.lr_at(s, steps) for s in range(steps)]
        self.assertTrue(all(0 <= x <= T.LR for x in lrs))
        peak = max(range(steps), key=lambda s: lrs[s])
        self.assertIn(peak, (4, 5))
        self.assertTrue(all(lrs[s] < lrs[s + 1] for s in range(peak - 1)))
        self.assertTrue(all(lrs[s] > lrs[s + 1] for s in range(peak + 1, steps - 1)))
        self.assertAlmostEqual(lrs[-1], T.LR * (0.5 / steps) / (1 - T.WARM))


if __name__ == "__main__":
    unittest.main(verbosity=1)
