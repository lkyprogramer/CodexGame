"""Tests for t54k_sum.py on synthetic run directories (no GPU)."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import t54k_sum as S  # noqa: E402

C = json.loads((HERE / "t54k_contract.json").read_text())
N = C["generate_tokens"]


def run_line(rep, tps, rounds):
    return f"run {rep}: prefill 38 tok 120.0 ms; decode {N - 1} tok in {(N - 1) / tps:.3f} s = {tps:.1f} tok/s; {rounds} rounds, {(N - 1) / rounds:.2f} tokens/round, acceptance 40.0% of 900 verified drafts"


def make(o, speed=lambda case, arm: 200.0 * (1.1 if arm == "on" else 1.0), tokens=lambda case, arm: list(range(N)), selftest_ok=True, g_rc=0, edit=None):
    o = Path(o)
    (o / "gen").mkdir(parents=True)
    lines = ["device 0: test"]
    for i in range(4):
        lines.append(f"{'PASS' if selftest_ok else 'FAIL'}  astral_df2_select    C1K T 1 rho 1: draft == target sample max_scaled_err=0")
    lines.append("PASS  astral_df2_select    greedy: no C1K, greedy prm and rho 0 agree bit for bit max_scaled_err=0")
    (o / "selftest.txt").write_text("\n".join(lines) + "\n")
    (o / "selftest.rc").write_text("0\n" if selftest_ok else "1\n")
    (o / "t45_sha.rc").write_text(f"{g_rc}\n")
    for i, k in enumerate(S.cases(C)):
        for arm, _ in S.arms(C, i):
            f = o / "gen" / f"{k['name']}_{arm}.txt"
            tps = speed(k, arm)
            body = [run_line(r, tps, 150) for r in range(3)]
            body.append(f"spec tokens: {json.dumps(tokens(k, arm))}")
            if k["name"] in C["check_cases"]:
                body.append(f"plain decode {N - 1} tok at 150.0 tok/s; spec output equals plain greedy for the first {N} / {N} tokens")
            f.write_text("\n".join(body) + "\n")
            f.with_suffix(".rc").write_text("0\n")
    if edit:
        edit(o)
    return o


def verdict(o):
    p = subprocess.run([sys.executable, "-I", str(HERE / "t54k_sum.py"), "sum", str(HERE / "t54k_contract.json"), str(o)], capture_output=True, text=True)
    last = [l for l in p.stdout.splitlines() if l.startswith("T54k verdict")]
    return p.returncode, (last[-1].split(": ", 1)[1] if last else p.stdout + p.stderr), p.stdout


class T54kTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.o = Path(self.tmp.name) / "run"

    def tearDown(self):
        self.tmp.cleanup()

    def test_plan_alternates_arms_and_marks_checks(self):
        lines = subprocess.run([sys.executable, "-I", str(HERE / "t54k_sum.py"), "plan", str(HERE / "t54k_contract.json")], capture_output=True, text=True, check=True).stdout.splitlines()
        self.assertEqual(len(lines), 63)
        self.assertEqual(lines[0].split()[8], "off")
        self.assertEqual(lines[1].split()[8], "on")
        self.assertEqual(sum(l.split()[7] == "1" for l in lines), 4)
        self.assertTrue(all(l.split()[4] == "20261202" for l in lines))

    def test_pass(self):
        rc, v, _ = verdict(make(self.o))
        self.assertEqual((rc, v), (0, "PASS"))

    def test_small_gain_is_no_benefit(self):
        rc, v, _ = verdict(make(self.o, speed=lambda k, a: 200.0 * (1.02 if a == "on" else 1.0)))
        self.assertEqual((rc, v), (0, "NO_BENEFIT"))

    def test_one_setting_below_one_is_no_benefit(self):
        sp = lambda k, a: 200.0 * ((0.99 if k["setting"] == "s2" else 1.10) if a == "on" else 1.0)
        rc, v, _ = verdict(make(self.o, speed=sp))
        self.assertEqual((rc, v), (0, "NO_BENEFIT"))

    def test_long_regression_is_no_benefit(self):
        sp = lambda k, a: 200.0 * ((0.95 if k["family"] == "long" else 1.10) if a == "on" else 1.0)
        rc, v, _ = verdict(make(self.o, speed=sp))
        self.assertEqual((rc, v), (0, "NO_BENEFIT"))

    def test_tool_is_not_gated(self):
        sp = lambda k, a: 200.0 * ((0.80 if k["family"] == "tool" else 1.10) if a == "on" else 1.0)
        rc, v, _ = verdict(make(self.o, speed=sp))
        self.assertEqual((rc, v), (0, "PASS"))

    def test_identity_difference_blocks_pass(self):
        tok = lambda k, a: [7 if (a == "on" and k["name"] == "p03_s2" and j == 100) else j for j in range(N)]
        rc, v, out = verdict(make(self.o, tokens=tok))
        self.assertEqual((rc, v), (1, "INVESTIGATE"))
        self.assertIn("p03_s2: first difference at token 100", out)

    def test_selftest_failure_is_fail(self):
        rc, v, _ = verdict(make(self.o, selftest_ok=False))
        self.assertEqual((rc, v), (1, "FAIL"))

    def test_greedy_failure_is_fail(self):
        rc, v, _ = verdict(make(self.o, g_rc=1))
        self.assertEqual((rc, v), (1, "FAIL"))

    def test_missing_c1k_selftest_lines_is_fail(self):
        def drop(o):
            t = (o / "selftest.txt").read_text().splitlines()
            (o / "selftest.txt").write_text("\n".join(l for l in t if "C1K T " not in l) + "\n")
        rc, v, _ = verdict(make(self.o, edit=drop))
        self.assertEqual((rc, v), (1, "FAIL"))

    def test_invalid_runs(self):
        def missing_run(o):
            f = o / "gen" / "p01_s1_on.txt"
            f.write_text("\n".join(l for l in f.read_text().splitlines() if not l.startswith("run 2")) + "\n")

        def duplicate_run(o):
            f = o / "gen" / "p01_s1_on.txt"
            f.write_text(f.read_text() + run_line(1, 220.0, 150) + "\n")

        def short_decode(o):
            f = o / "gen" / "p02_s3_off.txt"
            f.write_text(f.read_text().replace(f"decode {N - 1} tok", "decode 100 tok", 1))

        def rc_bad(o):
            (o / "gen" / "lf32k_s2_on.rc").write_text("1\n")

        def no_plain(o):
            f = o / "gen" / "p05_s2_off.txt"
            f.write_text("\n".join(l for l in f.read_text().splitlines() if not l.startswith("plain decode")) + "\n")

        def short_tokens(o):
            f = o / "gen" / "p07_s1_off.txt"
            f.write_text(f.read_text().replace("spec tokens: [0, ", "spec tokens: [", 1))

        def missing_file(o):
            (o / "gen" / "SF002_s1_on.txt").unlink()

        for i, fn in enumerate([missing_run, duplicate_run, short_decode, rc_bad, no_plain, short_tokens, missing_file]):
            o = Path(self.tmp.name) / f"bad{i}"
            rc, v, _ = verdict(make(o, edit=fn))
            self.assertEqual((rc, v), (1, "INVALID"), fn.__name__)

    def test_inputs_hash_check(self):
        d = Path(self.tmp.name) / "inputs"
        d.mkdir()
        meta = []
        import hashlib
        for fam in ("chat", "long", "tool"):
            for g in C["groups"][fam]:
                b = f"1 2 {g}\n".encode()
                (d / f"{g}.ids").write_bytes(b)
                meta.append({"group": g, "prompt_len": 3, "sha256": hashlib.sha256(b).hexdigest()})
        (d / "prompts.json").write_text(json.dumps(meta))
        self.assertEqual(S.cmd_inputs(C, d), 0)
        (d / "p04.ids").write_bytes(b"9\n")
        self.assertEqual(S.cmd_inputs(C, d), 1)


if __name__ == "__main__":
    unittest.main()
