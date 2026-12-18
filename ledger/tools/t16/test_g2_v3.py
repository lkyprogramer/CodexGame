"""CPU coverage for completeness of G2/V3's saved verify-model report."""
from pathlib import Path
import re
import tempfile
import unittest

from g2_judge import v3

HERE = Path(__file__).parent
SAVED = HERE / "results/g2/verify-model.txt"


class V3Test(unittest.TestCase):
    def test_two_complete_archived_reports(self):
        for path in (SAVED, HERE.parent / "t19/results_c/verify-model.txt"):
            with self.subTest(path=path):
                v3(path, archived=True)

    def test_rejects_incomplete_or_nonfinite_reports(self):
        report = SAVED.read_text()
        decode, prefill = report.split("\nprefill:\n")

        def without(stage, prefix):
            remaining, count = re.subn("^" + re.escape(prefix) + r".*\n", "", stage, flags=re.M)
            self.assertEqual(count, 1)
            return remaining

        duplicate = next(line for line in prefill.splitlines() if line.startswith("l_out-0 "))
        cases = {
            "bare PASS": "PASS\n",
            "decode missing layer": without(decode + "\n", "l_out-0 ") + "prefill:\n" + prefill,
            "prefill missing layer": decode + "\nprefill:\n" + without(prefill, "l_out-0 "),
            "prefill duplicate layer": decode + "\nprefill:\n" + duplicate + "\n" + prefill,
            "decode no terminal": without(decode + "\n", "decode  result_output ") + "prefill:\n" + prefill,
            "prefill no terminal": decode + "\nprefill:\n" + without(prefill, "result_output "),
            "nonfinite terminal": re.sub(r"(^result_output +max\|d\| )\S+", r"\1NaN", report, flags=re.M),
            "invalid layer sum": re.sub(r"(^l_out-0[^\n]+sum astral +)[^ ]+", r"\1inf", report, flags=re.M),
            "prefill over tolerance": re.sub(r"(^result_output +max\|d\| )\S+", r"\g<1>0.5", report, flags=re.M),
            "greedy picks disagree": re.sub(r"\(decode path: \d+\)", "(decode path: 1)", report),
        }
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "verify-model.txt"
            for name, contents in cases.items():
                with self.subTest(name=name):
                    self.assertNotEqual(contents, report)
                    path.write_text(contents)
                    with self.assertRaises(ValueError):
                        v3(path, archived=True)


    def test_live_requires_complete_candidate_coverage(self):
        report = SAVED.read_text()
        receipt = "verify-model coverage: slots 48, rows per layer 5, layer width 2304, terminal rows 1, vocab 200058"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "verify-model.txt"
            for coverage in ("", receipt.replace("layer 5", "layer 4") + "\n", (receipt + "\n") * 2):
                with self.subTest(coverage=coverage):
                    path.write_text(report.replace("\nPASS", "\n" + coverage + "PASS"))
                    with self.assertRaises(ValueError):
                        v3(path)
            path.write_text(report.replace("\nPASS", "\n" + receipt + "\nPASS"))
            v3(path)


if __name__ == "__main__":
    unittest.main()
