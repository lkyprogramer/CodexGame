import json
from pathlib import Path
import shutil
import tempfile
import unittest

from g2_judge import load, v56, v8

HERE = Path(__file__).parent
CONTRACT = load(HERE / "g2_cases.json")


class G2Test(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_both_archived_formats(self):
        for name, report in (("g2", "v567.json"), ("round2", "w2_v567.json")):
            with self.subTest(name=name):
                data = HERE / "results" / name
                v56(data, CONTRACT, None, report)
                v8(data, CONTRACT, archived=True)

    def test_reject_bad_archived_case_and_positions(self):
        source = HERE / "results/g2/v567.json"
        target = self.root / "v567.json"
        for key, value in (("n_gen_checked", 1), ("i", 15), ("plen", 500), ("v5_first_div", 100)):
            with self.subTest(key=key):
                d = load(source)
                d["rows"][0][key] = value
                target.write_text(json.dumps(d))
                with self.assertRaises(ValueError):
                    v56(self.root, CONTRACT, None)

    def test_reject_short_and_nonfinite_archived_v8(self):
        shutil.copytree(HERE / "results/g2/t13", self.root / "t13")
        log = self.root / "t13/spec_p00.txt"
        original = log.read_text()
        for value in ("8 / 1 positions, largest logit gap 0.301",
                      "8 / 512 positions, largest logit gap NaN",
                      "8 / 512 positions, largest logit gap 1.25"):
            with self.subTest(value=value):
                log.write_text(original.replace("8 / 512 positions, largest logit gap 0.301", value))
                with self.assertRaises(ValueError):
                    v8(self.root, CONTRACT, archived=True)

    def test_live_v8_verifies_positions_and_tokens(self):
        contract = {"prompt_lengths": [2], "v8_tokens": 2, "v8_max_gap": 1}
        (self.root / "seq").mkdir()
        (self.root / "seq/manifest.json").write_text('{"cases":[{"i":0,"ids":[1,2]}]}')
        t13 = self.root / "t13"
        t13.mkdir()
        (t13 / "STATUS").write_text("p00 rc=0\nDONE\n")
        (t13 / "p00.ids").write_text("1 2")
        log = t13 / "spec_p00.txt"
        original = ("spec tokens: [3, 4]\n"
                    "teacher-forced pos 0: token 3 argmax 4 gap 0.5\n"
                    "teacher-forced pos 1: token 4 argmax 4 gap 0.0\n"
                    "teacher-forced: spec token != plain argmax at 1 / 2 positions, largest logit gap 0.500\n")
        log.write_text(original)
        v8(self.root, contract)
        position = "teacher-forced pos 1: token 4 argmax 4 gap 0.0\n"
        for invalid in ("", position + position, position.replace("pos 1", "pos 2"),
                        position.replace("token 4", "token 3"), position.replace("gap 0.0", "gap NaN")):
            with self.subTest(row=invalid):
                log.write_text(original.replace(position, invalid))
                with self.assertRaises(ValueError):
                    v8(self.root, contract)


if __name__ == "__main__":
    unittest.main()
