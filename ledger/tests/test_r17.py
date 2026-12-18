import json
import os
import pathlib
import sys
import tempfile
import unittest

T = pathlib.Path(__file__).resolve().parent.parent / "tools" / "r17"
sys.path.insert(0, str(T))
import r17_sum as S  # noqa: E402

C = json.load(open(T / "r17_contract.json"))


def pair(mean, p99, n=1023):
    return {"positions": n, "kl_mean": mean, "kl_p99": p99, "top1": 0.99, "flips_margin_ge_0.5": 0}


def write(o, r2=(0.003, 0.03), noise=(0.002, 0.03), skip=(), n=1023, fail=()):
    st = []
    for m, L in C["runs"]:
        for a in ("ref", "r2", "t1k"):
            st.append("2026-12-04T00:00:00Z %s-%s-%d rc=%d" % (m, a, L, 1 if (m, a, L) in fail else 0))
            with open(os.path.join(o, "%s-%s-%d.log" % (m, a, L)), "w") as f:
                f.write("prefill %d tokens in %.3f s\n" % (L - 1024, 1.0 if a != "r2" else 0.76))
        if (m, L) in skip:
            continue
        with open(os.path.join(o, "kl-%s-%d.json" % (m, L)), "w") as f:
            json.dump({"0": pair(*r2, n=n), "1": pair(*noise, n=n)}, f)
    with open(os.path.join(o, "STATUS"), "w") as f:
        f.write("\n".join(st) + "\n")


class R17Sum(unittest.TestCase):
    def verdict(self, **kw):
        with tempfile.TemporaryDirectory() as o:
            write(o, **kw)
            return S.report(o, C)

    def test_go_within_noise(self):
        lines, v = self.verdict()
        self.assertEqual(v, "GO", lines)
        self.assertIn("prefill r2 / ref 0.760", lines[0])

    def test_floor_applies_when_noise_is_tiny(self):
        _, v = self.verdict(r2=(0.0049, 0.049), noise=(0.0001, 0.001))
        self.assertEqual(v, "GO")

    def test_mean_over_limit(self):
        _, v = self.verdict(r2=(0.02, 0.03))
        self.assertEqual(v, "NO_GO")

    def test_p99_over_limit(self):
        _, v = self.verdict(r2=(0.003, 0.2))
        self.assertEqual(v, "NO_GO")

    def test_missing_a1_file_invalid(self):
        _, v = self.verdict(skip=(("a1", 32768),))
        self.assertEqual(v, "INVALID")

    def test_missing_a4_file_only_reported(self):
        lines, v = self.verdict(skip=(("a4", 8192),))
        self.assertEqual(v, "GO")
        self.assertTrue(any("a4 8192: no KL file" in l for l in lines))

    def test_wrong_positions_invalid(self):
        _, v = self.verdict(n=1000)
        self.assertEqual(v, "INVALID")

    def test_failed_a1_run_invalid(self):
        _, v = self.verdict(fail=(("a1", "r2", 130944),))
        self.assertEqual(v, "INVALID")


if __name__ == "__main__":
    unittest.main()
