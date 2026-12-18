"""q4_14b_check (tools/q4/q4_14b_check.py): legal receipts pass; each broken fact fails: a grouped-kernel selftest case
missing, an X file off its sha256, an MTP depth off Q4-13M's rounds, a wrong moe_group or greedy field, spec tokens or
rounds off Q4-13's, a missing or failed run line; a spec gain below 2% on one prompt, or a plain decode more than 1%
slower, gives NO_BENEFIT; the gain is the median over the rounds (Q4-14b, v3.0.225)."""
import io, json, os, random, shutil, sys, tempfile, unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "q4"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_q4_14a_check as ta  # noqa: E402
import q4_14b_check as ck  # noqa: E402
import lq_pw04_check as pw4  # noqa: E402

N = pw4.N
SELFTEST = ta.SELFTEST + "".join("PASS  astral_gemv_nvfp4_grouped case %d\n" % i for i in range(ck.GROUPED_CASES))


def spec(tokens, rounds, group, ms, plain_ms):
    j = ta.spec(tokens, rounds, "gpu", ms, plain_ms)
    j["moe_group"] = group
    return j


class Check(unittest.TestCase):
    def setUp(self):
        base = ta.Check("test_pass_median_over_rounds")
        base.setUp()
        self.base = base
        self.q, self.q13, self.q13m, self.r8, self.pw05 = base.q, base.q13, base.q13m, base.r8, base.pw05
        Path(self.q, "K_selftest.log").write_text(SELFTEST)
        for p in ck.PROMPTS:
            os.remove(os.path.join(self.q, "H_%s.json" % p))
            tokens = base.tokens[p]
            rounds = json.loads(Path(self.q13, "S_%s.json" % p).read_text())["spec"]["rounds"]
            for k in range(1, ck.ROUNDS + 1):
                for x in ("old", "new"):
                    os.remove(os.path.join(self.q, "S_%s_%s_r%d.json" % (p, x, k)))
                Path(self.q, "S_%s_off_r%d.json" % (p, k)).write_text(json.dumps(spec(tokens, rounds, False, 5.0, 9.0)))
                Path(self.q, "S_%s_on_r%d.json" % (p, k)).write_text(json.dumps(spec(tokens, rounds, True, 6.0 if k == 2 else 4.5, 9.0)))
        self.write_status(ck.run_names())

    def write_status(self, names, rc=lambda n: "0"):
        Path(self.q, "STATUS").write_text("".join("2026-12-06T00:00:00Z %s rc=%s peak 100 MiB: ok\n" % (n, rc(n)) for n in names))

    def tearDown(self):
        self.base.tearDown()

    def reset(self):
        self.tearDown()
        self.setUp()

    def check(self, rcs="0"):
        return ck.check(self.q, self.q13, self.q13m, self.r8, self.pw05, rcs)

    def jedit(self, name, fn):
        path = Path(self.q, name)
        j = json.loads(path.read_text())
        fn(j)
        path.write_text(json.dumps(j))

    def assertFail(self, key):
        r = self.check()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertTrue(r["errors"][key], r["errors"])

    def test_pass_median_over_rounds(self):
        r = self.check()
        self.assertEqual(r["verdict"], "PASS", r["errors"])
        for p in ck.PROMPTS:
            self.assertAlmostEqual(r["gains"][p]["spec"]["median"], 0.1)
            self.assertAlmostEqual(r["gains"][p]["plain"]["median"], 0.0)
            self.assertLess(min(r["gains"][p]["spec"]["per_round"]), 0)

    def test_spec_gain_below_threshold(self):
        for k in range(1, ck.ROUNDS + 1):
            self.jedit("S_a3_on_r%d.json" % k, lambda j: j["spec"].update(decode_ms=4.92 * (N - 1)))
        self.assertEqual(self.check()["verdict"], "NO_BENEFIT")

    def test_plain_tolerance(self):
        for k in range(1, ck.ROUNDS + 1):
            self.jedit("S_l_on_r%d.json" % k, lambda j: j["plain"].update(decode_ms=9.045 * (N - 1)))
        self.assertEqual(self.check()["verdict"], "PASS")
        for k in range(1, ck.ROUNDS + 1):
            self.jedit("S_l_on_r%d.json" % k, lambda j: j["plain"].update(decode_ms=9.18 * (N - 1)))
        self.assertEqual(self.check()["verdict"], "NO_BENEFIT")

    def test_fields(self):
        self.jedit("S_a1_on_r3.json", lambda j: j.update(moe_group=False))
        self.assertFail("speed_runs")
        self.reset()
        self.jedit("S_a2_off_r1.json", lambda j: j.pop("moe_group"))
        self.assertFail("speed_runs")
        self.reset()
        self.jedit("S_l_on_r5.json", lambda j: j.update(greedy="host"))
        self.assertFail("speed_runs")

    def test_outputs(self):
        self.jedit("S_a2_on_r4.json", lambda j: j["spec"]["tokens"].__setitem__(9, 1000))
        self.assertFail("speed_runs")
        self.reset()
        self.jedit("S_a1_on_r1.json", lambda j: j["spec"]["rounds"][0].update(drafts=[1]))
        self.assertFail("speed_runs")

    def test_selftest(self):
        Path(self.q, "K_selftest.log").write_text(SELFTEST.replace("PASS  astral_gemv_nvfp4_grouped case 3", "FAIL  astral_gemv_nvfp4_grouped case 3"))
        self.assertFail("kernel")
        self.reset()
        Path(self.q, "K_selftest.log").write_text(SELFTEST.replace("PASS  astral_gemv_nvfp4_grouped case 3\n", ""))
        self.assertFail("kernel")

    def test_mtp_and_files(self):
        self.jedit("M_a2.json", lambda j: j["spec_runs"][1]["rounds"][2].update(bonus=1000))
        self.assertFail("mtp")
        self.reset()
        Path(self.q, "X", "s.ref.f32").write_bytes(b"other")
        self.assertFail("txn")
        self.reset()
        Path(self.q, "R_p3.logits.f32").write_bytes(b"other")
        self.assertFail("regression")

    def test_runs(self):
        names = ck.run_names()
        self.write_status(names[1:])
        self.assertFail("runs")
        self.write_status(names, lambda n: "3" if n == "S a3 on r2" else "0")
        self.assertFail("runs")
        self.write_status(names)
        self.assertEqual(self.check("1")["verdict"], "FAIL")

    def test_main_receipt(self):
        out = os.path.join(self.base.d, "q14b.json")
        argv = sys.argv
        sys.argv = ["q4_14b_check.py", self.q, "--q13", self.q13, "--q13m", self.q13m, "--r8", self.r8, "--pw05", self.pw05, "--rcs", "0", "--out", out]
        try:
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = ck.main()
        finally:
            sys.argv = argv
        self.assertEqual(rc, 0)
        self.assertEqual(buf.getvalue().strip().splitlines()[-1], "PASS")
        self.assertEqual(json.loads(Path(out).read_text())["verdict"], "PASS")


if __name__ == "__main__":
    unittest.main()
