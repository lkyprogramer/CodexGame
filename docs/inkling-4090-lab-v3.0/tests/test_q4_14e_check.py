"""q4_14e_check (tools/q4/q4_14e_check.py): legal receipts pass; each broken fact fails: a tiled-mix selftest case
missing, a wrong hc_tile or p1_prefill field, S tokens or rounds off Q4-13's, P tokens off Q4-14c's, Q tokens off the
first P_N of Q4-14d's p1 runs, spec off plain, a missing run line; a P0 prefill gain below GAIN on l or a long prompt, a P1
(Q) prefill gain below P1_GAIN, or a decode more than 1% slower, gives NO_BENEFIT (Q4-14e)."""
import io, json, os, sys, unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "q4"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_q4_14a_check as ta  # noqa: E402
import test_q4_14d_check as td  # noqa: E402
import q4_14a_check as a  # noqa: E402
import q4_14e_check as ck  # noqa: E402
import lq_pw04_check as pw4  # noqa: E402

N = pw4.N
SELFTEST = td.SELFTEST + "".join("PASS  astral_q4_hc_mix_tiled  case %d\n" % i for i in range(ck.TILE_CASES))


def spec(tokens, rounds, tile, p1, pre, steps, ms=4.0, plain_ms=9.0):
    j = ta.spec(tokens, rounds, "gpu", ms, plain_ms)
    j["plain"].update(prefill_ms=pre, steps=steps, decode_ms=plain_ms * steps)
    j["spec"].update(prefill_ms=pre + 5.0, decode_ms=ms * steps)
    j.update(moe_group=True, moe_sort=True, hc_tile=tile, p1_prefill=p1)
    return j


class Check(unittest.TestCase):
    def setUp(self):
        base = ta.Check("test_pass_median_over_rounds")
        base.setUp()
        self.base = base
        self.q, self.q13, self.q13m, self.r8, self.pw05 = base.q, base.q13, base.q13m, base.r8, base.pw05
        Path(self.q, "K_selftest.log").write_text(SELFTEST)
        self.q14c, self.q14d = os.path.join(base.d, "q14c"), os.path.join(base.d, "q14d")
        os.makedirs(self.q14c)
        os.makedirs(self.q14d)
        for p in ck.PROMPTS:
            os.remove(os.path.join(self.q, "H_%s.json" % p))
            tokens = base.tokens[p]
            rounds = json.loads(Path(self.q13, "S_%s.json" % p).read_text())["spec"]["rounds"]
            for k in range(1, a.ROUNDS + 1):
                for x in ("old", "new"):
                    os.remove(os.path.join(self.q, "S_%s_%s_r%d.json" % (p, x, k)))
            for k in range(1, ck.ROUNDS + 1):
                Path(self.q, "S_%s_off_r%d.json" % (p, k)).write_text(json.dumps(spec(tokens, rounds, False, "off", 1000.0, N - 1)))
                Path(self.q, "S_%s_on_r%d.json" % (p, k)).write_text(json.dumps(spec(tokens, rounds, True, "off", 920.0 if k != 4 else 1100.0, N - 1)))
        p1l = [(3 * j + 1) % 60 for j in range(N)]
        Path(self.q14d, "S_l_p1_r1.json").write_text(json.dumps(spec(p1l, [], False, "all", 500.0, N - 1)))
        self.p1_tokens = {"l": p1l[:ck.P_N]}
        for i, p in enumerate(ck.LONG):
            toks = [(7 * j + i) % 50 for j in range(ck.P_N)]
            Path(self.q14c, "P_%s_on_r1.json" % p).write_text(json.dumps(spec(toks, [], False, "off", 50000.0, ck.P_N - 1)))
            p1 = [(11 * j + i) % 40 for j in range(ck.P_N)]
            Path(self.q14d, "P_%s_p1_r1.json" % p).write_text(json.dumps(spec(p1, [], False, "all", 26000.0, ck.P_N - 1)))
            self.p1_tokens[p] = p1
            for k in range(1, ck.P_ROUNDS + 1):
                Path(self.q, "P_%s_off_r%d.json" % (p, k)).write_text(json.dumps(spec(toks, [], False, "off", 50000.0, ck.P_N - 1)))
                Path(self.q, "P_%s_on_r%d.json" % (p, k)).write_text(json.dumps(spec(toks, [], True, "off", 46000.0, ck.P_N - 1)))
        for p in ck.Q_PROMPTS:
            for k in range(1, ck.P_ROUNDS + 1):
                Path(self.q, "Q_%s_off_r%d.json" % (p, k)).write_text(json.dumps(spec(self.p1_tokens[p], [], False, "all", 3500.0, ck.P_N - 1)))
                Path(self.q, "Q_%s_on_r%d.json" % (p, k)).write_text(json.dumps(spec(self.p1_tokens[p], [], True, "all", 3000.0, ck.P_N - 1)))
        self.write_status(ck.run_names())

    def write_status(self, names, rc=lambda n: "0"):
        Path(self.q, "STATUS").write_text("".join("2026-12-07T00:00:00Z %s rc=%s peak 100 MiB: ok\n" % (n, rc(n)) for n in names))

    def tearDown(self):
        self.base.tearDown()

    def reset(self):
        self.tearDown()
        self.setUp()

    def check(self, rcs="0"):
        return ck.check(self.q, self.q13, self.q13m, self.r8, self.pw05, self.q14c, self.q14d, rcs)

    def jedit(self, name, fn):
        path = Path(self.q, name)
        j = json.loads(path.read_text())
        fn(j)
        path.write_text(json.dumps(j))

    def assertFail(self, key):
        r = self.check()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertTrue(r["errors"][key], r["errors"])

    def test_pass(self):
        r = self.check()
        self.assertEqual(r["verdict"], "PASS", r["errors"])
        self.assertAlmostEqual(r["gains"]["l"]["plain_prefill"]["median"], 0.08)
        self.assertLess(min(r["gains"]["l"]["plain_prefill"]["per_round"]), 0)
        self.assertAlmostEqual(r["gains"]["e3_12k"]["plain_prefill"]["median"], 0.08)
        self.assertAlmostEqual(r["p1_gains"]["e3_12k"]["median"], 1 - 3000.0 / 3500.0)
        self.assertEqual(r["report"]["Q"]["l"]["on"]["plain_prefill"], 3000.0)

    def test_prefill_gain_below(self):
        for k in range(1, ck.P_ROUNDS + 1):
            self.jedit("P_e3_8k_on_r%d.json" % k, lambda j: j["plain"].update(prefill_ms=48000.0))
        self.assertEqual(self.check()["verdict"], "NO_BENEFIT")

    def test_p1_gain_below(self):
        for k in range(1, ck.P_ROUNDS + 1):
            self.jedit("Q_l_on_r%d.json" % k, lambda j: j["plain"].update(prefill_ms=3200.0))
        r = self.check()
        self.assertEqual(r["verdict"], "NO_BENEFIT")
        self.assertAlmostEqual(r["p1_gains"]["l"]["median"], 1 - 3200.0 / 3500.0)

    def test_decode_slower(self):
        for k in range(1, ck.ROUNDS + 1):
            self.jedit("S_a2_on_r%d.json" % k, lambda j: j["spec"].update(decode_ms=4.1 * (N - 1)))
        self.assertEqual(self.check()["verdict"], "NO_BENEFIT")

    def test_fields(self):
        self.jedit("S_l_on_r2.json", lambda j: j.update(hc_tile=False))
        self.assertFail("speed_runs")
        self.reset()
        self.jedit("P_e3_12k_off_r1.json", lambda j: j.update(p1_prefill="all"))
        self.assertFail("long_runs")
        self.reset()
        self.jedit("Q_e3_12k_on_r3.json", lambda j: j.update(p1_prefill="off"))
        self.assertFail("p1_runs")

    def test_outputs(self):
        self.jedit("S_a1_on_r5.json", lambda j: (j["plain"]["tokens"].__setitem__(0, 1000), j["spec"]["tokens"].__setitem__(0, 1000)))
        self.assertFail("speed_runs")
        self.reset()
        self.jedit("P_e3_12k_on_r2.json", lambda j: (j["plain"]["tokens"].__setitem__(5, 1000), j["spec"]["tokens"].__setitem__(5, 1000)))
        self.assertFail("long_runs")
        self.reset()
        self.jedit("Q_l_off_r3.json", lambda j: (j["plain"]["tokens"].__setitem__(30, 1000), j["spec"]["tokens"].__setitem__(30, 1000)))
        self.assertFail("p1_runs")
        self.reset()
        self.jedit("Q_e3_12k_on_r1.json", lambda j: j["spec"]["tokens"].__setitem__(2, 1000))
        self.assertFail("p1_runs")
        self.reset()
        os.remove(os.path.join(self.q14d, "S_l_p1_r1.json"))
        self.assertFail("p1_runs")
        self.reset()
        os.remove(os.path.join(self.q, "P_e3_8k_on_r1.json"))
        r = self.check()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertIsNone(r["gains"])

    def test_selftest_and_files(self):
        Path(self.q, "K_selftest.log").write_text(SELFTEST.replace("PASS  astral_q4_hc_mix_tiled  case 7\n", ""))
        self.assertFail("kernel")
        self.reset()
        Path(self.q, "K_selftest.log").write_text(SELFTEST.replace("PASS  astral_gemm_bf16_tf32  case 3\n", ""))
        self.assertFail("kernel")
        self.reset()
        Path(self.q, "R_p1.layers.f32").write_bytes(b"other")
        self.assertFail("regression")

    def test_runs(self):
        names = ck.run_names()
        self.assertEqual(len(names), 1 + 2 + 3 + 4 + 40 + 12 + 12)
        self.write_status([n for n in names if n != "Q e3_12k on r3"])
        self.assertFail("runs")
        self.write_status(names + ["P e3_8k off r1"])
        self.assertFail("runs")

    def test_main_receipt(self):
        out = os.path.join(self.base.d, "q14e.json")
        argv = sys.argv
        sys.argv = ["q4_14e_check.py", self.q, "--q13", self.q13, "--q13m", self.q13m, "--r8", self.r8, "--pw05", self.pw05,
                    "--q14c", self.q14c, "--q14d", self.q14d, "--rcs", "0", "--out", out]
        try:
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = ck.main()
        finally:
            sys.argv = argv
        self.assertEqual(rc, 0)
        self.assertEqual(buf.getvalue().strip().splitlines()[-1], "PASS")


if __name__ == "__main__":
    unittest.main()
