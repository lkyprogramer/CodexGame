"""Tests for t55d_sum.py on synthetic run directories (no GPU)."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import t55c_sum as S  # noqa: E402

C = json.loads((HERE / "t55d_contract.json").read_text())
N = C["generate_tokens"]
SHA = "dd1f54f7f472c2a248c5db3f22db25579d24bfc7bb17d3a9f570b38162434059"


def run_line(rep, tps, rounds=150):
    return f"run {rep}: prefill 40 tok 120.0 ms; decode {N - 1} tok in {(N - 1) / tps:.3f} s = {tps:.1f} tok/s; {rounds} rounds, {(N - 1) / rounds:.2f} tokens/round, acceptance 40.0% of 900 verified drafts"


def make(o, speed=lambda k, arm: 200.0 * (1.05 if arm == "chance" else 1.0), tokens=lambda k, arm: list(range(N)), sha=SHA, differ=True, edit=None):
    o = Path(o)
    (o / "gen").mkdir(parents=True)
    (o / "executable.sha256").write_text(f"{sha}  /x/astral-b9894b4\n")
    for i, k in enumerate(S.cases(C)):
        for arm in S.arms(i):
            f = o / "gen" / f"{k['name']}_{arm}.txt"
            f.write_text("\n".join([run_line(r, speed(k, arm)) for r in range(3)] + [f"spec tokens: {json.dumps(tokens(k, arm))}"]) + "\n")
            f.with_suffix(".rc").write_text("0\n")
            kk = [1, 3, 7] if (arm == "chance" and differ) else [2, 3, 4]
            (o / "gen" / f"{k['name']}_{arm}.rounds.jsonl").write_text("".join(json.dumps({"pos": 1, "k": x, "acc": 1, "ms": 10.0}) + "\n" for x in kk))
    if edit:
        edit(o)
    return o


def verdict(o):
    p = subprocess.run([sys.executable, "-I", str(HERE / "t55d_sum.py"), "sum", str(HERE / "t55d_contract.json"), str(o)], capture_output=True, text=True)
    last = [l for l in p.stdout.splitlines() if l.startswith("T55d verdict")]
    return p.returncode, (last[-1].split(": ", 1)[1] if last else p.stdout + p.stderr)


class T55dTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.n = 0

    def tearDown(self):
        self.tmp.cleanup()

    def o(self):
        self.n += 1
        return Path(self.tmp.name) / f"run{self.n}"

    def test_plan_and_contract_sha(self):
        lines = subprocess.run([sys.executable, "-I", str(HERE / "t55d_sum.py"), "plan", str(HERE / "t55d_contract.json")], capture_output=True, text=True, check=True).stdout.splitlines()
        self.assertEqual(len(lines), 9)
        self.assertIn(SHA, C["executable"])

    def test_pass(self):
        self.assertEqual(verdict(make(self.o())), (0, "PASS"))

    def test_no_benefit_bucket_and_overall(self):
        self.assertEqual(verdict(make(self.o(), speed=lambda k, arm: 200.0 * (0.99 if arm == "chance" and k["bucket"] == "64k" else 1.06 if arm == "chance" else 1.0))), (0, "NO_BENEFIT"))
        self.assertEqual(verdict(make(self.o(), speed=lambda k, arm: 200.0 * (1.02 if arm == "chance" else 1.0))), (0, "NO_BENEFIT"))

    def test_fail_and_investigate_and_invalid(self):
        self.assertEqual(verdict(make(self.o(), sha="0" * 64)), (1, "FAIL"))
        self.assertEqual(verdict(make(self.o(), differ=False)), (1, "FAIL"))
        self.assertEqual(verdict(make(self.o(), tokens=lambda k, arm: list(range(N)) if arm == "burst" or k["name"] != "64k_1" else [0] + list(range(1, N))[::-1])), (1, "INVESTIGATE"))
        self.assertEqual(verdict(make(self.o(), edit=lambda o: (o / "gen" / "128k_0_chance.rc").write_text("1\n"))), (1, "INVALID"))


if __name__ == "__main__":
    unittest.main(verbosity=1)
