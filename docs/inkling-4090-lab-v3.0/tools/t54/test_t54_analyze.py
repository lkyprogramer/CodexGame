"""Tests of the numpy side of the T54 analysis (run on the 4090: python -I test_t54_analyze.py)."""
import importlib.util
import json
import math
import struct
import tempfile
import unittest
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


lib, an = load("t54_lib"), load("t54_analyze")


class Analyze(unittest.TestCase):
    def test_philox_matches_reference(self):
        rng = np.random.default_rng(3)
        for _ in range(20):
            c0, k0, k1 = (int(v) for v in rng.integers(0, 2**32, 3))
            ids = rng.integers(0, 201024, 5)
            got = an.philox_np(c0, ids, k0, k1)
            self.assertEqual([int(v) for v in got], [lib.philox(c0, int(i), k0, k1) for i in ids])

    def test_nucleus(self):
        y = np.log(np.array([0.5, 0.3, 0.15, 0.05], dtype=np.float32))
        self.assertEqual(int((y >= an.nucleus_cut(y, 0.75)).sum()), 2)
        self.assertEqual(an.nucleus_cut(y, 1.0), -np.inf)
        tie = np.array([0.0, -1.0, -1.0, -5.0], dtype=np.float32)
        self.assertEqual(int((tie >= an.nucleus_cut(tie, 0.6)).sum()), 3)
        pr = an.probs(y, an.nucleus_cut(y, 0.75))
        self.assertAlmostEqual(pr[0], 0.625, places=6)
        self.assertEqual(pr[2], 0.0)

    def test_sampler_frequencies(self):
        p = np.array([0.5, 0.3, 0.15, 0.05])
        y = np.log(p).astype(np.float32)
        n = 20000
        counts = np.zeros(4)
        for pos in range(n):
            counts[an.sample(y, -np.inf, pos, 42)] += 1
        sd = np.sqrt(p * (1 - p) / n)
        self.assertTrue(np.all(np.abs(counts / n - p) < 4 * sd), counts / n)
        # top-p 0.75 keeps two tokens with renormalised weights 0.625 / 0.375.
        cut = an.nucleus_cut(y, 0.75)
        counts = np.zeros(4)
        for pos in range(n):
            counts[an.sample(y, cut, pos, 7)] += 1
        self.assertEqual(counts[2] + counts[3], 0)
        self.assertLess(abs(counts[0] / n - 0.625), 4 * math.sqrt(0.625 * 0.375 / n))

    def test_selector_and_codebooks(self):
        rng = np.random.default_rng(5)
        vocab, rank = 40, 8
        pred = rng.normal(size=(vocab, rank)).astype(np.float32)
        succ = rng.normal(size=(vocab, rank)).astype(np.float32)
        bits = lambda a: (a.view(np.uint32) >> 16).astype(np.uint16)
        pb, sb = bits(pred), bits(succ)
        hdr = {"candidate_selector.predecessor_codebook": {"dtype": "BF16", "shape": [vocab, rank], "data_offsets": [0, pb.nbytes]},
               "candidate_selector.successor_codebook": {"dtype": "BF16", "shape": [vocab, rank], "data_offsets": [pb.nbytes, pb.nbytes + sb.nbytes]}}
        h = json.dumps(hdr).encode()
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "m.safetensors"
            path.write_bytes(struct.pack("<Q", len(h)) + h + pb.tobytes() + sb.tobytes())
            P, S = an.codebooks(str(path))
            cand = [int(v) for v in rng.choice(vocab, 16, replace=False)]
            cand_v = [float(v) for v in rng.normal(size=16) * 5]
            gate = [float(v) for v in rng.normal(size=rank)]
            s, best, ch = an.select(P, S, 3, cand, cand_v, gate, 30.0)
            f = lambda u: [float(x) for x in an.bf16(u)]
            want = lib.selector_score([f(S[c]) for c in cand], f(P[3]), gate, cand_v, 30.0)
            for a, b in zip(s, want):
                self.assertAlmostEqual(a, b, places=9)
            self.assertEqual(best, lib.first_argmax(want))
            self.assertAlmostEqual(ch, 1 / sum(math.exp(x - want[best]) for x in want), places=9)
            s2, _, ch2 = an.select(P, S, 4, cand, cand_v, gate, 30.0)
            self.assertNotAlmostEqual(ch, ch2, places=6)


if __name__ == "__main__":
    unittest.main()
