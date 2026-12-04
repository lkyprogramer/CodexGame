"""XM-00: corpus and window plan, receipt verification with its negative controls, bits per byte."""
import json
import math
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PKG / "tools" / "xm"))
import xm
import xm_run
sys.path.insert(0, str(PKG / "tools" / "xm" / "strata"))
import strata_xm


class XM(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.out, cls.plan = xm.selftest(cls.tmp / "st")
        cls.good = xm.fake_rows(cls.plan, cls.tmp / "st" / "corpus")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_clean_results_accepted_and_every_control_rejected(self):
        self.assertEqual(self.out["clean"], [])
        controls = {k: v for k, v in self.out.items() if k.startswith("NC")}
        self.assertEqual(len(controls), 8)
        self.assertTrue(all(controls.values()), controls)

    def test_plan_shape(self):
        kinds = {}
        for it in self.plan["items"]:
            kinds[it["kind"]] = kinds.get(it["kind"], 0) + 1
        c = xm.CONTRACT
        self.assertEqual(kinds["e1l"], len(c["e1"]["long"]["corpora"]) * c["e1"]["long"]["positions"] * len(c["e1"]["long"]["context_bytes"]))
        self.assertEqual(kinds["e3"], len(c["e3"]["prompts"]))
        for it in self.plan["items"]:
            if it["kind"] == "e1l":
                # the start moves forward to a character start: at most 3 continuation bytes
                self.assertTrue(0 <= it["context"] - (it["score_from"] - it["start"]) <= 3)
            if it["kind"] != "e3":
                self.assertTrue(it["start"] < it["score_from"] < it["end"])
        # The long-window variants of one position score the same bytes.
        segs = {}
        for it in self.plan["items"]:
            if it["kind"] == "e1l":
                segs.setdefault((it["corpus"], it["position"]), set()).add((it["score_from"], it["end"]))
        self.assertTrue(all(len(v) == 1 for v in segs.values()))

    def test_char_boundaries(self):
        d = "a😀b".encode()
        self.assertEqual([xm.cb(d, i) for i in range(len(d) + 1)], [0, 1, 5, 5, 5, 5, 6])
        corpus = self.tmp / "st" / "corpus"
        for it in self.plan["items"]:
            raw = (corpus / (it["corpus"] + ".txt")).read_bytes()[it["start"]:it["end"]]
            raw.decode("utf-8")

    def test_bpb_and_paired_interval(self):
        worse = xm.fake_rows(self.plan, self.tmp / "st" / "corpus", bpt=1.25)
        t = xm.bpb_table(self.plan, self.good, worse, reps=300)
        for g, row in t.items():
            self.assertAlmostEqual(row["a"], 1 / math.log(2), places=9)
            self.assertAlmostEqual(row["b_minus_a"], 0.25 / math.log(2), places=9)
            lo, hi = row["ci95"]
            self.assertTrue(lo <= row["b_minus_a"] <= hi)

    def test_profiles_are_mutually_exclusive(self):
        for name, pr in xm.CONTRACT["profiles"].items():
            self.assertEqual(xm.profile_of(dict(pr["env"])), name)
        self.assertIsNone(xm.profile_of({"XM_ENGINE": "astral"}))
        # XM-00b: the engine treats ASTRAL_KV8=0 as KV8 on, so it selects no profile.
        self.assertIsNone(xm.profile_of(dict(xm.CONTRACT["profiles"]["inkling/A1/f16"]["env"], ASTRAL_KV8="0")))

    def test_splits_are_deterministic(self):
        ids = [it["id"] for it in self.plan["items"]]
        self.assertEqual([xm.split_of(i) for i in ids], [it["split"] for it in self.plan["items"]])
        self.assertEqual({xm.split_of(i) for i in ids}, {"dev", "accept", "confirm"})

    def test_e3_table(self):
        rows = json.loads(json.dumps(self.good))
        for r in rows:
            if r["item"].startswith("e3/"):
                r["output_bytes_after_first"] = 900
                r["device"] = {"peak_mib": 20000.0, "power_w_mean": 300.0}
        rounds = [rows, rows, rows]
        t = xm.e3_table(self.plan, rounds)["a"]
        self.assertEqual(len(t), len(xm.CONTRACT["e3"]["prompts"]))
        m = next(iter(t.values()))
        self.assertAlmostEqual(m["decode_tok_s"]["median"], 255 / 0.009, places=6)
        self.assertAlmostEqual(m["decode_byte_s"]["median"], 900 / 0.009, places=6)
        self.assertEqual(m["ttft_ms"], {"median": 1.1, "min": 1.1, "max": 1.1, "n": 3})
        self.assertEqual(m["peak_device_mib"]["max"], 20000.0)

    def test_e3_rows_need_three_phases(self):
        rows = json.loads(json.dumps(self.good))
        e3 = next(r for r in rows if r["item"].startswith("e3/"))
        e3["receipt"]["phases"] = e3["receipt"]["phases"][:2]
        self.assertTrue(any("phases" in p for p in xm.verify(self.plan, rows)))



class Runner(unittest.TestCase):
    def test_e3_annotation_windows(self):
        smi = "2026/12/04 12:00:00.000, 1000, 50.0\n2026/12/04 12:00:01.000, 21000, 310.0\n" \
              "2026/12/04 12:00:02.000, 22000, [N/A]\n2026/12/04 12:00:05.000, 9000, 80.0\nbad line\n"
        s = xm_run.parse_smi(smi)
        self.assertEqual(len(s), 4)
        t0 = s[0][0]
        rows = [{"output_ids": [1, 2, 3], "receipt": {"phases": [{"phase": "prefill", "ms": 500.0}, {"phase": "ttft", "ms": 500.0},
                 {"phase": "decode", "ms": 1000.0}]}}]
        tb = {1: b"ab", 2: None, 3: b"c"}
        out = xm_run.annotate_e3(rows, [t0 + 2.2], s, tb, {2: "<|x|>"})
        d = out[0]["device"]
        self.assertEqual((d["peak_mib"], d["power_w_mean"], d["samples"]), (22000.0, 310.0, 2))
        self.assertEqual((out[0]["output_bytes"], out[0]["output_bytes_after_first"]), (2 + 5 + 1, 5 + 1))
        self.assertIsNone(xm_run.annotate_e3(rows, [], s, tb, {})[0]["device"])

    def test_byte_alphabet_is_a_bijection(self):
        d = xm_run.byte_decoder()
        self.assertEqual(sorted(d.values()), list(range(256)))
        self.assertEqual(d["!"], 33)
        self.assertEqual(d[chr(0x120)], 32)  # GPT-2 maps the space byte to U+0120

    def test_first_scored_token_starts_at_or_after_the_offset(self):
        pieces = [b"ab", b"cd", b"e", b"fgh"]
        offs, first = xm_run.attribute(pieces, 3)
        self.assertEqual((offs, first), ([0, 2, 4, 5], 2))
        self.assertEqual(xm_run.attribute(pieces, 4)[1], 2)
        self.assertEqual(xm_run.attribute(pieces, 9)[1], None)

    def test_only_byte_level_bpe(self):
        sp = {"model": {"type": "BPE", "byte_fallback": True, "vocab": {}}, "pre_tokenizer": {"type": "Metaspace"}}
        with self.assertRaises(SystemExit):
            xm_run.token_bytes(sp)
        bl = {"model": {"type": "BPE", "vocab": {"a": 0, chr(0x120) + "b": 1}}, "pre_tokenizer": {"type": "ByteLevel"}}
        self.assertEqual(xm_run.token_bytes(bl), {0: b"a", 1: b" b"})


if __name__ == "__main__":
    unittest.main()


class Strata(unittest.TestCase):
    REPORT = ("prompt  : 1 2 3 4\noutput  : 7 8 9\n"
              "decode                   3 tokens in 30.0 ms  ->  100.00 tok/s\n"
              "prefill                  3 tokens in 12.0 ms  ->  250.00 tok/s  (time to first token 22.5 ms)\n")

    def test_report_and_phases(self):
        out, dec, pre = strata_xm.parse_report(self.REPORT)
        self.assertEqual((out, dec, pre), ([7, 8, 9], (3, 30.0), (3, 12.0, 22.5)))
        # decode = 30.0 - (22.5 - 12.0): the two steps after the first token
        self.assertEqual(strata_xm.phases(4, 3, dec, pre), [("prefill", 12.0), ("ttft", 22.5), ("decode", 19.5)])
        with self.assertRaises(ValueError):
            strata_xm.phases(5, 3, dec, pre)
        with self.assertRaises(ValueError):
            strata_xm.parse_report("output  : 1\n")

    def test_receipt_passes_the_checks(self):
        ident = {"engine_commit": "119f81f2", "binary_sha256": "a" * 64, "model_id": "m", "asset_manifest_sha256": "b" * 64,
                 "numerics_profile": "qwen4/strata/ud-q4km", "tokenizer_sha256": "c" * 64}
        job = {"item": "e3/en/1k", "ids": [1, 2, 3, 4], "decode_tokens": 3, "prompt_bytes": 1024}
        r = strata_xm.receipt(ident, job, [("prefill", 12.0), ("ttft", 22.5), ("decode", 19.5)])
        self.assertEqual(xm.receipt_problems(r), [])

    def test_engine_args(self):
        w = Path("/w")
        self.assertEqual(strata_xm.engine_args("--pack {pack} --native {trunk} --kv fp16", w), ["--pack", "/w/pack", "--native", "/w/trunk.gguf", "--kv", "fp16"])
        with self.assertRaises(SystemExit):
            strata_xm.engine_args("--pack {pack} --max-new 9", w)

