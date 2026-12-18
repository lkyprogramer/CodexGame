#!/usr/bin/env python3
"""Tests for tools/q4/q4_17_m2a_check.py on a synthetic queue directory."""
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools", "q4"))
import q4_17_m2a_check as c  # noqa: E402


def put(q, name, obj):
    with open(os.path.join(q, name), "w") as f:
        if isinstance(obj, str):
            f.write(obj)
        elif isinstance(obj, list):
            f.write("".join(json.dumps(x) + "\n" for x in obj))
        else:
            json.dump(obj, f)


def nll_rows(items, scale=1.0):
    return [{"item": it, "token_nll": [scale * (1.0 + 0.01 * (i % 7)), 0.5], "window_sha256": "w" + it, "first_scored_byte": 3}
            for i, it in enumerate(items)]


def build(q):
    rc = lambda stem, v=0: put(q, stem + ".rc", "%d\n" % v)
    rc("K_selftest")
    put(q, "K_selftest.log", "...\n230 / 230 cases passed\n")
    spec = {"plain": {"tokens": [1, 2, 3]}, "spec": {"tokens": [1, 2, 3], "equal_to_plain": True, "rounds": [{}]}}
    for p in c.PROMPTS:
        for s in ("F", "D"):
            rc("C_%s_%s" % (p, s))
            put(q, "C_%s_%s.json" % (p, s), spec)
    items = ["e1s/en/%03d" % i for i in range(c.E1_ITEMS)]
    for a in "bqk":
        rc("E_" + a)
        put(q, "E_%s.jsonl" % a, nll_rows(items))
    lb = lambda bs, v: [{"item": "lb/t17/%d" % b, "token_nll": [v] * 8, "window_sha256": "w%d" % b, "first_scored_byte": 1} for b in bs]
    rc("N_b")
    put(q, "N_b.jsonl", lb(c.BINS_B, 0.30))
    rc("N_q")
    put(q, "N_q.jsonl", lb(c.BINS_K, 0.30))
    rc("N_k")
    put(q, "N_k.jsonl", lb(c.BINS_K, 0.305))
    rc("N200_k")
    put(q, "N200_k.jsonl", lb([200704], 0.31))
    rc("R_q")
    rc("R_k")
    put(q, "recall.rc", "0\n")
    layers = {l: {"positions": 129024, "mean": 1.0 if l == "3" else 0.9, "p01": 0.5, "identical_share": 1.0 if l == "3" else 0.2} for l in c.QSA}
    put(q, "recall_k_vs_q.json", {"layers": layers, "min_layer_mean": 0.9})
    for L in c.TIERS:
        rc("L_%d_k" % L)
        put(q, "L_%d_k.json" % L, {"ids": L, "capacity": L + 2048, "plain": {"tokens": list(range(256)), "prefill_ms": 1.0, "decode_ms": 255.0, "steps": 255},
                                    "memory": {"total": 24109 << 20, "used": [{"mark": "end", "used": 23191 << 20}], "ledger_match": True, "kv": "fp8", "dense": "q8"}})
    case = lambda m, t, d, found: {"mode": m, "tokens_target": t, "depth": d, "key": "%s%d%s" % (m, t, d), "fit_ok": True, "found": found}
    ks = [case(m, t, d, True) for t in c.TIERS for m in ("single", "vt") for d in ((0.1, 0.25, 0.5, 0.75, 0.9) if m == "single" else (0.5, 0.9))]
    put(q, "H_k.jsonl", ks)
    put(q, "H_q.jsonl", [r for r in ks if r["tokens_target"] <= 131072])


class Check(unittest.TestCase):
    def setUp(self):
        self.q = tempfile.mkdtemp()
        build(self.q)

    def tearDown(self):
        shutil.rmtree(self.q)

    def result(self):
        return c.check(self.q)

    def test_pass(self):
        r = self.result()
        self.assertEqual(r["result"], "PASS", json.dumps(r["gates"], default=str)[:2000])

    def test_c0_difference_fails(self):
        put(self.q, "C_a2_F.json", {"plain": {"tokens": [1, 2, 4]}, "spec": {"tokens": [1, 2, 4], "equal_to_plain": True, "rounds": []}})
        r = self.result()
        self.assertEqual(r["gates"]["G1"]["status"], "FAIL")
        self.assertEqual(r["result"], "FAIL")

    def test_e1_degradation_fails(self):
        items = ["e1s/en/%03d" % i for i in range(c.E1_ITEMS)]
        put(self.q, "E_k.jsonl", nll_rows(items, 1.02))
        self.assertEqual(self.result()["gates"]["G3"]["status"], "FAIL")

    def test_bin_delta_fails(self):
        put(self.q, "N_k.jsonl", [{"item": "lb/t17/%d" % b, "token_nll": [0.33] * 8, "window_sha256": "w%d" % b, "first_scored_byte": 1} for b in c.BINS_K])
        self.assertEqual(self.result()["gates"]["G3"]["status"], "FAIL")

    def test_recall_first_layer_must_be_identical(self):
        d = json.load(open(os.path.join(self.q, "recall_k_vs_q.json")))
        d["layers"]["3"]["identical_share"] = 0.99
        put(self.q, "recall_k_vs_q.json", d)
        self.assertEqual(self.result()["gates"]["G3"]["status"], "FAIL")

    def test_margin_fails(self):
        put(self.q, "L_204800_k.json", {"ids": 204800, "capacity": 206848, "plain": {"tokens": list(range(256)), "prefill_ms": 1.0, "decode_ms": 1.0, "steps": 255},
                                        "memory": {"total": 24109 << 20, "used": [{"mark": "end", "used": 23700 << 20}], "ledger_match": True, "kv": "fp8", "dense": "q8"}})
        self.assertEqual(self.result()["gates"]["G4"]["status"], "FAIL")

    def test_truncation_fails(self):
        put(self.q, "L_131072_k.json", {"ids": 131000, "capacity": 133120, "plain": {"tokens": list(range(256)), "prefill_ms": 1.0, "decode_ms": 1.0, "steps": 255},
                                        "memory": {"total": 24109 << 20, "used": [{"mark": "end", "used": 22000 << 20}], "ledger_match": True, "kv": "fp8", "dense": "q8"}})
        self.assertEqual(self.result()["gates"]["G4"]["status"], "FAIL")

    def test_needle_k_below_q_fails(self):
        rows = [json.loads(l) for l in open(os.path.join(self.q, "H_k.jsonl"))]
        rows[5]["found"] = False  # a vt case at 32,768 that q found
        put(self.q, "H_k.jsonl", rows)
        r = self.result()
        self.assertEqual(r["gates"]["G5"]["status"], "FAIL")

    def test_unfitted_needle_is_incomplete(self):
        rows = [json.loads(l) for l in open(os.path.join(self.q, "H_q.jsonl"))]
        rows[0]["fit_ok"] = False
        put(self.q, "H_q.jsonl", rows)
        self.assertEqual(self.result()["result"], "INCOMPLETE")

    def test_busy_run_is_incomplete_and_fail_wins(self):
        put(self.q, "E_q.rc", "98\n")
        self.assertEqual(self.result()["result"], "INCOMPLETE")
        put(self.q, "K_selftest.log", "229 / 230 cases passed\n")
        self.assertEqual(self.result()["result"], "FAIL")


if __name__ == "__main__":
    unittest.main()
