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
        self.assertEqual(len(controls), 7)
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

    def test_splits_are_deterministic(self):
        ids = [it["id"] for it in self.plan["items"]]
        self.assertEqual([xm.split_of(i) for i in ids], [it["split"] for it in self.plan["items"]])
        self.assertEqual({xm.split_of(i) for i in ids}, {"dev", "accept", "confirm"})

    def test_e3_rows_need_three_phases(self):
        rows = json.loads(json.dumps(self.good))
        e3 = next(r for r in rows if r["item"].startswith("e3/"))
        e3["receipt"]["phases"] = e3["receipt"]["phases"][:2]
        self.assertTrue(any("phases" in p for p in xm.verify(self.plan, rows)))


if __name__ == "__main__":
    unittest.main()
