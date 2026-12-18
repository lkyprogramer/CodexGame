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


def labelled(segments, archive=True, startup=None):
    with tempfile.TemporaryDirectory() as t:
        d = Path(t)
        (d / "ids.json").write_text(json.dumps(IDS))
        (d / "identity.txt").write_text("reps 1\n")
        (d / "k2.jsonl").write_text("".join(json.dumps(dict(set=x["set"], case=x["case"], decode_tps=100.0)) + "\n" for x in IDS))
        (d / "k2.rounds.jsonl").write_text("".join(json.dumps(r) + "\n" for s in segments for r in s))
        if startup is not None:
            (d / "k2.startup_rounds").write_text(f"{startup}\n")
        command = [sys.executable, "-I", str(TOOL), t]
        if archive:
            command.append("--archive")
        r = subprocess.run(command, capture_output=True, text=True)
        if r.returncode:
            assert "round attribution failed" in r.stderr, r.stderr
            return False
        return "k2: mapped 5 requests" in r.stdout


class T21Labels(unittest.TestCase):
    # The historical 9-round fixtures consume 18 out of the required 511
    # decode tokens. Keep the scenarios and end each valid request at budget.
    REQ = [seg(len(x["ids"]), 256) for x in [IDS[0]] + IDS]
    WARM = seg(4, 4)

    def test_no_one_or_two_warm_ups(self):
        for n in (0, 1, 2):
            self.assertTrue(labelled([self.WARM] * n + self.REQ))

    def test_a_split_request_is_not_taken_for_a_warm_up(self):
        split = [seg(38, 4), seg(1000, 252)] + self.REQ[1:]
        self.assertFalse(labelled(split))
        self.assertFalse(labelled([self.WARM] + split))
        self.assertFalse(labelled([seg(4, 5)] + self.REQ))      # not 4 rounds
        self.assertFalse(labelled([seg(6, 4)] + self.REQ))      # not from position 4

    def test_the_count_alone_is_not_enough(self):
        self.assertFalse(labelled([self.WARM] + self.REQ[1:]))          # a request is missing
        self.assertFalse(labelled(self.REQ[:2] + [self.REQ[3], self.REQ[2], self.REQ[4]]))

    def test_live_requires_recorded_startup_and_complete_budget(self):
        self.assertFalse(labelled([self.WARM] * 2 + self.REQ, archive=False))
        self.assertFalse(labelled([self.WARM] * 2 + self.REQ, archive=False, startup=4))
        self.assertTrue(labelled([self.WARM] * 2 + self.REQ, archive=False, startup=8))
        self.assertFalse(labelled([seg(38, 9), *self.REQ[1:]], archive=False, startup=0))


if __name__ == "__main__":
    unittest.main()
