#!/usr/bin/env python3
"""Tests for tools/q4/q4_17_m2b_check.py on a synthetic queue directory."""
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools", "q4"))
import q4_17_m2b_check as c  # noqa: E402

TOTAL = 24109 << 20


def put(q, name, obj):
    with open(os.path.join(q, name), "w") as f:
        if isinstance(obj, str):
            f.write(obj)
        elif isinstance(obj, list):
            f.write("".join(json.dumps(x) + "\n" for x in obj))
        else:
            json.dump(obj, f)


def rounds(n, accepted=3):
    return [{"pos": 10 + i, "anchor": i, "drafts": [1, 2, 3], "accepted": accepted, "bonus": 7, "draft_ms": 0.1 * i, "verify_ms": 1.0}
            for i in range(n)]


def spec_json(arm, toks, n_rounds=4, produced=None, end=None, ids=10, cap=None):
    d = {"ids": list(range(ids)), "capacity": cap or ids + 2048, "plain": {"tokens": toks, "prefill_ms": 1.0, "decode_ms": 255.0, "steps": 255},
         "spec": {"tokens": toks, "produced": produced or len(toks) + 2, "decode_ms": 100.0, "rounds": rounds(n_rounds), "equal_to_plain": True},
         "memory": {"total": TOTAL, "used": [{"mark": "end", "used": end or (23000 << 20)}], "ledger_match": True, "kv": "fp8", "dense": "q8"}}
    if arm in ("ka", "kad"):
        d["weight_arena"] = [100, 200]
    d["draft_dense"] = "q8" if arm == "kad" else "bf16"
    if arm == "kad":
        d["draft_arena"] = [50, 60]
    return d


def build(q):
    os.makedirs(os.path.join(q, "ref"))
    rc = lambda stem, v=0: put(q, stem + ".rc", "%d\n" % v)
    rc("K_selftest")
    put(q, "K_selftest.log", "...\n221 / 221 cases passed\n")
    toks = list(range(192))
    for p in c.PROMPTS:
        for arm in ("k", "ka", "kad"):
            rc("S_%s_%s" % (p, arm))
            put(q, "S_%s_%s.json" % (p, arm), spec_json(arm, toks))
    for L in c.TIERS:
        ref = list(range(1000, 1256))
        put(q, os.path.join("ref", "L_%d_k.json" % L), {"ids": L, "plain": {"tokens": ref}})
        rc("L_%d_kad" % L)
        put(q, "L_%d_kad.json" % L, spec_json("kad", ref, n_rounds=68, ids=L, end=23581 << 20))
    rc("X")
    rows = []
    for L in c.X_TIERS:
        for m in ("tok", "txt"):
            for tag, n in (("plain", 1), ("spec", c.X_SPEC_ROUNDS)):
                for r in range(1, n + 1):
                    rows.append({"tag": "%s%d.%s" % (m, L, tag), "round": r, "status": 200, "finish": "length", "completion_tokens": 256,
                                 "prompt_tokens": L, "prompt_ids": L, "text_sha256": "h%s%d" % (m, L), "ttft_s": 1.0, "decode_ms_per_token": 5.0})
    put(q, "X.jsonl", rows)
    put(q, "X.smi.csv", "2026/12/07 14:00:00.000, 1\n2026/12/07 14:00:00.100, 23590\n")


class Check(unittest.TestCase):
    def setUp(self):
        self.q = tempfile.mkdtemp()
        build(self.q)

    def tearDown(self):
        shutil.rmtree(self.q)

    def result(self):
        return c.check(self.q)

    def j(self, name):
        with open(os.path.join(self.q, name)) as f:
            return json.load(f)

    def rows(self):
        with open(os.path.join(self.q, "X.jsonl")) as f:
            return [json.loads(l) for l in f]

    def test_pass(self):
        r = self.result()
        self.assertEqual(r["result"], "PASS", json.dumps(r["gates"], default=str)[:2000])

    def test_round_timings_do_not_count(self):
        d = self.j("S_a1_ka.json")
        for x in d["spec"]["rounds"]:
            x["verify_ms"] += 3.0
        put(self.q, "S_a1_ka.json", d)
        self.assertEqual(self.result()["result"], "PASS")

    def test_ka_round_difference_fails(self):
        d = self.j("S_a2_ka.json")
        d["spec"]["rounds"][1]["accepted"] = 2
        put(self.q, "S_a2_ka.json", d)
        self.assertEqual(self.result()["gates"]["G1"]["status"], "FAIL")

    def test_kad_token_difference_fails(self):
        d = self.j("S_l_kad.json")
        d["plain"]["tokens"][5] = -1
        d["spec"]["tokens"][5] = -1
        put(self.q, "S_l_kad.json", d)
        self.assertEqual(self.result()["gates"]["G1"]["status"], "FAIL")

    def test_missing_draft_arena_fails(self):
        d = self.j("S_a3_kad.json")
        del d["draft_arena"]
        put(self.q, "S_a3_kad.json", d)
        self.assertEqual(self.result()["gates"]["G1"]["status"], "FAIL")

    def test_long_tier_must_match_m2a(self):
        d = self.j("L_131072_kad.json")
        d["plain"]["tokens"][-1] = 7
        d["spec"]["tokens"][-1] = 7
        put(self.q, "L_131072_kad.json", d)
        self.assertEqual(self.result()["gates"]["G2"]["status"], "FAIL")

    def test_margin_fails(self):
        put(self.q, "L_204800_kad.json", spec_json("kad", list(range(1000, 1256)), n_rounds=68, ids=204800, end=23600 << 20))
        self.assertEqual(self.result()["gates"]["G2"]["status"], "FAIL")

    def test_truncation_fails(self):
        put(self.q, "L_65536_kad.json", spec_json("kad", list(range(1000, 1256)), n_rounds=68, ids=65000, cap=67584))
        self.assertEqual(self.result()["gates"]["G2"]["status"], "FAIL")

    def test_acceptance_drop_fails(self):
        for p in c.PROMPTS:
            put(self.q, "S_%s_kad.json" % p, spec_json("kad", list(range(192)), n_rounds=5))
        r = self.result()
        self.assertEqual(r["gates"]["G3"]["status"], "FAIL")
        self.assertEqual(r["gates"]["G1"]["status"], "PASS")

    def test_service_output_difference_fails(self):
        rows = self.rows()
        rows[-1]["text_sha256"] = "other"
        put(self.q, "X.jsonl", rows)
        self.assertEqual(self.result()["gates"]["G4"]["status"], "FAIL")

    def test_service_margin_fails(self):
        put(self.q, "X.smi.csv", "t, 23700\n")
        self.assertEqual(self.result()["gates"]["G4"]["status"], "FAIL")

    def test_service_missing_request_is_incomplete(self):
        rows = self.rows()[:-1]
        put(self.q, "X.jsonl", rows)
        r = self.result()
        self.assertEqual(r["gates"]["G4"]["status"], "INCOMPLETE")
        self.assertEqual(r["result"], "INCOMPLETE")

    def test_gpu_busy_is_incomplete(self):
        put(self.q, "L_32768_kad.rc", "98\n")
        self.assertEqual(self.result()["result"], "INCOMPLETE")

    def test_failed_run_fails(self):
        put(self.q, "S_a1_kad.rc", "1\n")
        self.assertEqual(self.result()["result"], "FAIL")


if __name__ == "__main__":
    unittest.main()
