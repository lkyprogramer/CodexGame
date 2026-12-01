"""t21_analyze.py: which rounds belong to which request."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / "tools" / "t21" / "t21_analyze.py"
IDS = [{"set": s, "case": i, "ids": [0] * n} for i, (s, n) in enumerate((("sn", 38), ("sc", 50), ("ln", 600), ("lc", 900)))]


def seg(pos, n, k=2):
    return [{"pos": pos + 2 * i, "k": k, "acc": 1, "ms": 8.0} for i in range(n)]


def labelled(segments):
    with tempfile.TemporaryDirectory() as t:
        d = Path(t)
        (d / "ids.json").write_text(json.dumps(IDS))
        (d / "identity.txt").write_text("reps 1\n")
        (d / "k2.jsonl").write_text("".join(json.dumps(dict(set=x["set"], case=x["case"], decode_tps=100.0)) + "\n" for x in IDS))
        (d / "k2.rounds.jsonl").write_text("".join(json.dumps(r) + "\n" for s in segments for r in s))
        r = subprocess.run([sys.executable, "-I", str(TOOL), t], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        return "labels skipped" not in r.stdout


class T21Labels(unittest.TestCase):
    REQ = [seg(len(x["ids"]), 9) for x in [IDS[0]] + IDS]
    WARM = seg(4, 4)

    def test_no_one_or_two_warm_ups(self):
        for n in (0, 1, 2):
            self.assertTrue(labelled([self.WARM] * n + self.REQ))

    def test_a_split_request_is_not_taken_for_a_warm_up(self):
        split = [seg(38, 4), seg(1000, 5)] + self.REQ[1:]
        self.assertFalse(labelled(split))
        self.assertFalse(labelled([self.WARM] + split))
        self.assertFalse(labelled([seg(4, 5)] + self.REQ))      # not 4 rounds
        self.assertFalse(labelled([seg(6, 4)] + self.REQ))      # not from position 4

    def test_the_count_alone_is_not_enough(self):
        self.assertFalse(labelled([self.WARM] + self.REQ[1:]))          # a request is missing
        self.assertFalse(labelled(self.REQ[:2] + [self.REQ[3], self.REQ[2], self.REQ[4]]))


if __name__ == "__main__":
    unittest.main()
