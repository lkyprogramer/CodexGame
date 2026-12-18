"""Tests for t55c_sum.py on synthetic run directories (no GPU)."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import t55c_sum as S  # noqa: E402

C = json.loads((HERE / "t55c_contract.json").read_text())
N = C["generate_tokens"]


def run_line(rep, tps, rounds=150):
    return f"run {rep}: prefill 40 tok 120.0 ms; decode {N - 1} tok in {(N - 1) / tps:.3f} s = {tps:.1f} tok/s; {rounds} rounds, {(N - 1) / rounds:.2f} tokens/round, acceptance 40.0% of 900 verified drafts"


def make(o, speed=lambda k, arm: 200.0 * (1.08 if arm == "chance" else 1.0), tokens=lambda k, arm: list(range(N)), unit_ok=True, g_rc=0, k1=True, edit=None):
    o = Path(o)
    (o / "gen").mkdir(parents=True)
    (o / "unit.rc").write_text("0\n" if unit_ok else "101\n")
    (o / "unit.txt").write_text("test dspark::scratch_tests::chance_window_follows_the_chance_product ... ok\ntest result: ok. 1 passed\n" if unit_ok else "test result: FAILED\n")
    (o / "t45_sha.rc").write_text(f"{g_rc}\n")
    for i, k in enumerate(S.cases(C)):
        for arm in S.arms(i):
            f = o / "gen" / f"{k['name']}_{arm}.txt"
            body = [run_line(r, speed(k, arm)) for r in range(3)] + [f"spec tokens: {json.dumps(tokens(k, arm))}"]
            f.write_text("\n".join(body) + "\n")
            f.with_suffix(".rc").write_text("0\n")
            kk = [1, 3, 7] if (arm == "chance" and k1) else [2, 3, 4]
            (o / "gen" / f"{k['name']}_{arm}.rounds.jsonl").write_text("".join(json.dumps({"pos": 1, "k": x, "acc": 1, "ms": 10.0}) + "\n" for x in kk))
    if edit:
        edit(o)
    return o


def verdict(o):
    p = subprocess.run([sys.executable, "-I", str(HERE / "t55c_sum.py"), "sum", str(HERE / "t55c_contract.json"), str(o)], capture_output=True, text=True)
    last = [l for l in p.stdout.splitlines() if l.startswith("T55c verdict")]
    return p.returncode, (last[-1].split(": ", 1)[1] if last else p.stdout + p.stderr), p.stdout


class T55cTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.n = 0

    def tearDown(self):
        self.tmp.cleanup()

    def o(self):
        self.n += 1
        return Path(self.tmp.name) / f"run{self.n}"

    def test_plan(self):
        lines = subprocess.run([sys.executable, "-I", str(HERE / "t55c_sum.py"), "plan", str(HERE / "t55c_contract.json")], capture_output=True, text=True, check=True).stdout.splitlines()
        self.assertEqual(len(lines), 21)
        self.assertEqual([l.split()[5] for l in lines[:2]], ["burst", "chance"])
        self.assertEqual(sum(l.split()[4] == "1" for l in lines), 4)

    def test_pass(self):
        self.assertEqual(verdict(make(self.o()))[:2], (0, "PASS"))

    def test_small_short_gain_is_no_benefit(self):
        sp = lambda k, a: 200.0 * ((1.02 if k["bucket"] == "short" else 1.10) if a == "chance" else 1.0)
        self.assertEqual(verdict(make(self.o(), speed=sp))[:2], (0, "NO_BENEFIT"))

    def test_long_bucket_below_one_is_no_benefit(self):
        sp = lambda k, a: 200.0 * ((0.99 if k["bucket"] == "200k" else 1.10) if a == "chance" else 1.0)
        self.assertEqual(verdict(make(self.o(), speed=sp))[:2], (0, "NO_BENEFIT"))

    def test_overall_below_gate_is_no_benefit(self):
        sp = lambda k, a: 200.0 * ((1.03 if k["bucket"] == "short" else 1.01) if a == "chance" else 1.0)
        self.assertEqual(verdict(make(self.o(), speed=sp))[:2], (0, "NO_BENEFIT"))

    def test_identity_difference(self):
        tok = lambda k, a: [9 if (a == "chance" and k["name"] == "64k_1" and j == 300) else j for j in range(N)]
        rc, v, out = verdict(make(self.o(), tokens=tok))
        self.assertEqual((rc, v), (1, "INVESTIGATE"))
        self.assertIn("64k_1: first difference at token 300", out)

    def test_unit_greedy_engaged(self):
        self.assertEqual(verdict(make(self.o(), unit_ok=False))[:2], (1, "FAIL"))
        self.assertEqual(verdict(make(self.o(), g_rc=1))[:2], (1, "FAIL"))
        self.assertEqual(verdict(make(self.o(), k1=False))[:2], (1, "FAIL"))

    def test_invalid(self):
        def missing_run(o):
            f = o / "gen" / "short_3_chance.txt"
            f.write_text("\n".join(l for l in f.read_text().splitlines() if not l.startswith("run 1")) + "\n")

        def rc_bad(o):
            (o / "gen" / "200k_1_burst.rc").write_text("1\n")

        def short_decode(o):
            f = o / "gen" / "32k_2_burst.txt"
            f.write_text(f.read_text().replace(f"decode {N - 1} tok", "decode 12 tok", 1))

        def dup_tokens(o):
            f = o / "gen" / "short_0_burst.txt"
            f.write_text(f.read_text() + f"spec tokens: {json.dumps(list(range(N)))}\n")

        for fn in (missing_run, rc_bad, short_decode, dup_tokens):
            self.assertEqual(verdict(make(self.o(), edit=fn))[:2], (1, "INVALID"), fn.__name__)

    def test_inputs(self):
        run = self.o()
        w2 = Path(self.tmp.name) / "w2"
        w2.mkdir()
        for p in C["buckets"][0]["prompts"]:
            (w2 / f"{p}.ids").write_text(f"1 2 {p[1:]}\n")
        corpus = Path(self.tmp.name) / "ids.json"
        corpus.write_text(json.dumps(list(range(310761))))
        self.assertEqual(S.cmd_inputs(C, run, w2, corpus), 0)
        got = (run / "inputs" / "200k_1.ids").read_text().split()
        self.assertEqual((len(got), got[0]), (204800, "80000"))
        self.assertEqual((run / "inputs" / "short_11.ids").read_text(), "1 2 15\n")


if __name__ == "__main__":
    unittest.main()
