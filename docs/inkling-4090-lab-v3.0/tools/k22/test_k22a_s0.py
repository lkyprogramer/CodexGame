#!/usr/bin/env python3
"""CPU tests for k22a_s0.py on a synthetic nsys-like sqlite. usage: python3 -IB test_k22a_s0.py"""
import importlib.util
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("k22a_s0", HERE / "k22a_s0.py")
K = importlib.util.module_from_spec(spec)
spec.loader.exec_module(K)
CFG = {"text_config": {"num_hidden_layers": 4, "local_layer_ids": [0, 1, 2], "sliding_window_size": 1024, "num_attention_heads": 24, "head_dim": 128}}


def make(d, launches):
    db = Path(d) / "t.sqlite"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE StringIds (id INTEGER, value TEXT)")
    con.execute("CREATE TABLE CUPTI_ACTIVITY_KIND_KERNEL (start INTEGER, end INTEGER, shortName INTEGER)")
    ids = {}
    t = 0
    for name, ms in launches:
        if name not in ids:
            ids[name] = len(ids)
            con.execute("INSERT INTO StringIds VALUES (?, ?)", (ids[name], name))
        con.execute("INSERT INTO CUPTI_ACTIVITY_KIND_KERNEL VALUES (?, ?, ?)", (t, t + int(ms * 1e6), ids[name]))
        t += int(ms * 1e6) + 1000
    con.commit()
    con.close()
    (Path(d) / "cfg.json").write_text(json.dumps(CFG))
    return str(db), str(Path(d) / "cfg.json")


class Analyse(unittest.TestCase):
    def test_split_and_flops(self):
        L = 4096  # two chunks, loop of 2 passes over 4 layers -> 8 attention launches per chunk
        launches = []
        for c in range(2):
            for i in range(8):
                launches.append(("gemm", 1.0))
                launches.append(("astral_ink_attn_prefill_kv8", (1.0 + 2.0 * c) if i % 4 == 3 else 0.5))
        with tempfile.TemporaryDirectory() as d:
            out = K.analyse(*make(d, launches), L, True)
        self.assertEqual((out["launches_per_chunk"], out["chunks"]), (8, 2))
        self.assertEqual((out["global"]["ms"], out["swa"]["ms"]), (8.0, 6.0))
        self.assertAlmostEqual(out["global"]["share"], 8.0 / 30.0, places=4)
        pairs_g = 2 * (2048 * 2049 // 2 + (2048 * 2048 + 2048 * 2049 // 2))  # 2 global launches per chunk
        self.assertAlmostEqual(out["global"]["tflops"], round(4 * 24 * 128 * pairs_g / 0.008 / 1e12, 1), places=1)
        self.assertEqual((out["global"]["growth"], out["swa"]["growth"]), (3.0, 1.0))
        self.assertEqual(K.pairs(0, 4, 2), 1 + 2 + 2 + 2)
        self.assertEqual(K.pairs(2, 2, 0), 2 * 2 + 3)

    def test_rejects_uneven_launches(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(SystemExit):
                K.analyse(*make(d, [("astral_ink_attn_prefill", 1.0)] * 7), 4096)


class Decide(unittest.TestCase):
    def test_rule(self):
        base = {"length": 130944, "kv8": True, "kernel_ms": 100.0,
                "swa": {"ms": 5, "share": 0.05, "tflops": 10, "chunk_ms_first_last": [1, 1], "growth": 1.0}}
        for share, frac, growth, want in ((0.20, 0.5, 60.0, "step 1 GO"), (0.14, 0.5, 60.0, "step 1 NO_BENEFIT"),
                                          (0.20, 0.7, 60.0, "step 1 NO_BENEFIT"), (0.20, 0.5, 1.5, "INCONCLUSIVE")):
            with tempfile.TemporaryDirectory() as d:
                x = dict(base, **{"global": {"ms": 20, "share": share, "tflops": 80, "peak_fraction": frac, "chunk_ms_first_last": [1, growth], "growth": growth}})
                (Path(d) / "summary_130944.json").write_text(json.dumps(x))
                import io, contextlib
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    self.assertEqual(K.decide(d), 1 if want == "INCONCLUSIVE" else 0)
                self.assertIn(want, buf.getvalue())


if __name__ == "__main__":
    unittest.main(verbosity=1)
