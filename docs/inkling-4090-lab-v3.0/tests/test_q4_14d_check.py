"""q4_14d_check (tools/q4/q4_14d_check.py): legal receipts pass; each broken fact fails: a TF32 or P1 MoE selftest case
missing, a wrong p1_prefill field, p0 tokens or rounds off Q4-13's, p1 rounds that disagree or spec off plain, p0's E1
NLLs off Q4-09's, p1's equal to p0's, a missing or non-finite item, a group or the pooled NLL ratio outside its bound
(either way for groups), a missing run line; a prefill speedup below the bound on l or a long prompt, or a plain decode
more than 1% slower, gives NO_BENEFIT (Q4-14d)."""
import io, json, math, os, sys, unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "q4"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_q4_14a_check as ta  # noqa: E402
import q4_14a_check as a  # noqa: E402
import q4_14d_check as ck  # noqa: E402
import lq_pw04_check as pw4  # noqa: E402

N = pw4.N
SELFTEST = ta.SELFTEST + "".join("PASS  astral_gemv_nvfp4_grouped case %d\n" % i for i in range(15)) \
    + "".join("PASS  astral_gemv_nvfp4_sorted case %d\n" % i for i in range(12)) \
    + "".join("PASS  astral_gemm_bf16_tf32  case %d\n" % i for i in range(ck.TF32_CASES)) \
    + "".join("PASS  q4 P1 routed experts (launch_mma)  case %d\n" % i for i in range(ck.MOE_CASES))
ITEMS = ["e1s/en/%03d" % i for i in range(12)] + ["e1s/java/%03d" % i for i in range(12)] \
    + ["e1l/en/%d/%s" % (i, c) for i in range(4) for c in ("4k", "28k")]


def spec(tokens, rounds, p1, pre, steps, plain_ms=9.0):
    j = ta.spec(tokens, rounds, "gpu", 4.0, plain_ms)
    j["plain"].update(prefill_ms=pre, steps=steps, decode_ms=plain_ms * steps)
    j["spec"].update(prefill_ms=pre + 5.0, decode_ms=4.0 * steps)
    j.update(moe_group=True, moe_sort=True, p1_prefill=p1)
    return j


def nll_row(item, k, scale=1.0):
    vals = [(0.5 + ((7 * j + k) % 13) / 10.0) * scale for j in range(40)]
    return {"item": item, "token_nll": vals, "window_sha256": "%064x" % k, "first_scored_byte": 4097, "reconstruct_ok": True}


def wjl(path, rows):
    Path(path).write_text("".join(json.dumps(r) + "\n" for r in rows))


class Check(unittest.TestCase):
    def setUp(self):
        base = ta.Check("test_pass_median_over_rounds")
        base.setUp()
        self.base = base
        self.q, self.q13, self.q13m, self.r8, self.pw05 = base.q, base.q13, base.q13m, base.r8, base.pw05
        Path(self.q, "K_selftest.log").write_text(SELFTEST)
        for p in ck.PROMPTS:
            os.remove(os.path.join(self.q, "H_%s.json" % p))
            for k in range(1, a.ROUNDS + 1):
                for x in ("old", "new"):
                    os.remove(os.path.join(self.q, "S_%s_%s_r%d.json" % (p, x, k)))
            tokens = base.tokens[p]
            rounds = json.loads(Path(self.q13, "S_%s.json" % p).read_text())["spec"]["rounds"]
            for k in range(1, ck.ROUNDS + 1):
                Path(self.q, "S_%s_p0_r%d.json" % (p, k)).write_text(json.dumps(spec(tokens, rounds, "off", 1000.0, N - 1)))
                Path(self.q, "S_%s_p1_r%d.json" % (p, k)).write_text(json.dumps(spec(tokens, [], "all", 500.0 if k != 2 else 900.0, N - 1)))
        for i, p in enumerate(ck.LONG):
            toks = [(7 * j + i) % 50 for j in range(ck.P_N)]
            for k in range(1, ck.ROUNDS + 1):
                Path(self.q, "P_%s_p0_r%d.json" % (p, k)).write_text(json.dumps(spec(toks, [], "off", 50000.0, ck.P_N - 1)))
                Path(self.q, "P_%s_p1_r%d.json" % (p, k)).write_text(json.dumps(spec(toks[:3] + [1] * (ck.P_N - 3), [], "all", 26000.0, ck.P_N - 1)))
        self.q409 = os.path.join(base.d, "q409")
        os.makedirs(self.q409)
        ref = [nll_row(it, k) for k, it in enumerate(ITEMS)]
        wjl(os.path.join(self.q409, "e1.jsonl"), ref)
        wjl(os.path.join(self.q, "E_p0.jsonl"), ref)
        p1 = []
        for k, it in enumerate(ITEMS):
            r = nll_row(it, k)
            r["token_nll"] = [v + (0.003 if j % 2 else -0.003) for j, v in enumerate(r["token_nll"])]
            p1.append(r)
        wjl(os.path.join(self.q, "E_p1.jsonl"), p1)
        self.write_status(ck.run_names())

    def write_status(self, names, rc=lambda n: "0"):
        Path(self.q, "STATUS").write_text("".join("2026-12-06T00:00:00Z %s rc=%s peak 100 MiB: ok\n" % (n, rc(n)) for n in names))

    def tearDown(self):
        self.base.tearDown()

    def reset(self):
        self.tearDown()
        self.setUp()

    def check(self, rcs="0"):
        return ck.check(self.q, self.q13, self.q13m, self.r8, self.pw05, self.q409, rcs)

    def jedit(self, name, fn):
        path = Path(self.q, name)
        j = json.loads(path.read_text())
        fn(j)
        path.write_text(json.dumps(j))

    def eedit(self, arm, fn):
        path = Path(self.q, "E_%s.jsonl" % arm)
        rows = [json.loads(l) for l in path.read_text().splitlines()]
        rows = [r for r in (fn(r) for r in rows) if r is not None]
        wjl(path, rows)

    def scale_p1(self, pred, f):
        def g(r):
            if pred(r["item"]):
                r["token_nll"] = [v * f for v in r["token_nll"]]
            return r
        self.eedit("p1", g)

    def assertFail(self, key):
        r = self.check()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertTrue(r["errors"][key], r["errors"])

    def assertQualityFail(self):
        r = self.check()
        self.assertFalse(any(r["errors"].values()), r["errors"])
        self.assertFalse(r["quality"]["quality_pass"])
        self.assertEqual(r["verdict"], "FAIL")

    def test_pass(self):
        r = self.check()
        self.assertEqual(r["verdict"], "PASS", r["errors"])
        self.assertAlmostEqual(r["speed"]["l"]["prefill_speedup"]["median"], 2.0)
        self.assertAlmostEqual(min(r["speed"]["l"]["prefill_speedup"]["per_round"]), 1000.0 / 900.0)
        self.assertAlmostEqual(r["speed"]["e3_12k"]["prefill_speedup"]["median"], 50000.0 / 26000.0)
        self.assertNotIn("plain_decode_gain", r["speed"]["e3_8k"])
        self.assertAlmostEqual(r["quality"]["pooled_ratio"], 1.0, places=9)
        self.assertEqual(sorted(r["quality"]["groups"]), ["e1l/en/28k", "e1l/en/4k", "e1s/en", "e1s/java"])
        self.assertEqual(r["quality"]["groups"]["e1l/en/28k"]["items"], 4)
        self.assertEqual(r["quality"]["tokens"], 40 * len(ITEMS))
        self.assertAlmostEqual(r["quality"]["mean_abs_token_delta"], 0.003)

    def test_speedup_below(self):
        for k in range(1, ck.ROUNDS + 1):
            self.jedit("P_e3_8k_p1_r%d.json" % k, lambda j: j["plain"].update(prefill_ms=31000.0))
        self.assertEqual(self.check()["verdict"], "NO_BENEFIT")
        self.reset()
        for k in range(1, ck.ROUNDS + 1):
            self.jedit("S_l_p1_r%d.json" % k, lambda j: j["plain"].update(prefill_ms=600.0))
        self.assertEqual(self.check()["verdict"], "NO_BENEFIT")

    def test_short_prompt_prefill_not_gated(self):
        for k in range(1, ck.ROUNDS + 1):
            self.jedit("S_a1_p1_r%d.json" % k, lambda j: j["plain"].update(prefill_ms=1000.0))
        self.assertEqual(self.check()["verdict"], "PASS")

    def test_plain_decode_slower(self):
        for k in range(1, ck.ROUNDS + 1):
            self.jedit("S_a3_p1_r%d.json" % k, lambda j: j["plain"].update(decode_ms=9.2 * (N - 1)))
        self.assertEqual(self.check()["verdict"], "NO_BENEFIT")
        self.reset()
        for k in range(1, ck.ROUNDS + 1):
            self.jedit("S_a3_p1_r%d.json" % k, lambda j: j["spec"].update(decode_ms=6.0 * (N - 1)))
        self.assertEqual(self.check()["verdict"], "PASS")

    def test_fields(self):
        self.jedit("S_l_p1_r2.json", lambda j: j.update(p1_prefill="dense"))
        self.assertFail("speed_runs")
        self.reset()
        self.jedit("P_e3_12k_p0_r1.json", lambda j: j.update(p1_prefill="all"))
        self.assertFail("long_runs")
        self.reset()
        self.jedit("S_a2_p0_r3.json", lambda j: j.update(moe_sort=False))
        self.assertFail("speed_runs")

    def test_outputs(self):
        self.jedit("S_a1_p0_r3.json", lambda j: (j["plain"]["tokens"].__setitem__(0, 1000), j["spec"]["tokens"].__setitem__(0, 1000)))
        self.assertFail("speed_runs")
        self.reset()
        self.jedit("S_a2_p1_r2.json", lambda j: (j["plain"]["tokens"].__setitem__(9, 1000), j["spec"]["tokens"].__setitem__(9, 1000)))
        self.assertFail("speed_runs")
        self.reset()
        self.jedit("P_e3_8k_p1_r3.json", lambda j: j["spec"]["tokens"].__setitem__(1, 1000))
        self.assertFail("long_runs")
        self.reset()
        os.remove(os.path.join(self.q, "P_e3_8k_p1_r1.json"))
        r = self.check()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertIsNone(r["speed"])

    def test_xm_identity(self):
        self.eedit("p0", lambda r: dict(r, token_nll=[r["token_nll"][0] + 1e-12] + r["token_nll"][1:]) if r["item"] == "e1s/java/003" else r)
        self.assertFail("xm")
        self.reset()
        self.eedit("p1", lambda r: dict(r, window_sha256="0" * 64) if r["item"] == "e1s/en/001" else r)
        self.assertFail("xm")
        self.reset()
        self.eedit("p1", lambda r: None if r["item"] == "e1l/en/2/28k" else r)
        self.assertFail("xm")
        self.reset()
        self.eedit("p1", lambda r: dict(r, token_nll=r["token_nll"][:-1] + [float("nan")]) if r["item"] == "e1s/en/004" else r)
        self.assertFail("xm")
        self.reset()
        self.eedit("p1", lambda r: dict(r, token_nll=r["token_nll"][:-1]) if r["item"] == "e1s/en/004" else r)
        self.assertFail("xm")
        self.reset()
        Path(self.q, "E_p1.jsonl").write_text(Path(self.q, "E_p0.jsonl").read_text())
        self.assertFail("xm")

    def test_quality_group(self):
        self.scale_p1(lambda it: it.startswith("e1l/en/") and it.endswith("/4k"), 1 + 1.5 * ck.GROUP_TOL)
        self.assertQualityFail()
        self.reset()
        self.scale_p1(lambda it: it.startswith("e1s/java/"), 1 - 1.5 * ck.GROUP_TOL)
        self.assertQualityFail()
        self.reset()
        self.scale_p1(lambda it: it.startswith("e1l/en/") and it.endswith("/4k"), 1 + 0.5 * ck.GROUP_TOL)
        r = self.check()
        self.assertEqual(r["verdict"], "PASS", r["quality"])

    def test_quality_pooled(self):
        self.scale_p1(lambda it: True, 1 + 2 * ck.POOLED_TOL)
        r = self.check()
        self.assertGreater(r["quality"]["pooled_ci95"][1], 1 + ck.POOLED_TOL)
        self.assertQualityFail()
        self.reset()
        self.scale_p1(lambda it: True, 1 - 2 * ck.POOLED_TOL)
        self.assertEqual(self.check()["verdict"], "PASS")

    def test_selftest(self):
        Path(self.q, "K_selftest.log").write_text(SELFTEST.replace("PASS  astral_gemm_bf16_tf32  case 7\n", ""))
        self.assertFail("kernel")
        self.reset()
        Path(self.q, "K_selftest.log").write_text(SELFTEST.replace("PASS  q4 P1 routed experts (launch_mma)  case 2\n", ""))
        self.assertFail("kernel")
        self.reset()
        Path(self.q, "R_p1.layers.f32").write_bytes(b"other")
        self.assertFail("regression")

    def test_runs(self):
        names = ck.run_names()
        self.assertEqual(len(names), 1 + 2 + 3 + 4 + 24 + 12 + 2)
        self.write_status([n for n in names if n != "E p1"])
        self.assertFail("runs")
        self.write_status(names + ["S a1 p0 r1"])
        self.assertFail("runs")
        self.write_status(names, rc=lambda n: "1" if n == "P e3_12k p1 r2" else "0")
        self.assertFail("runs")

    def test_main_receipt(self):
        out = os.path.join(self.base.d, "q14d.json")
        argv = sys.argv
        sys.argv = ["q4_14d_check.py", self.q, "--q13", self.q13, "--q13m", self.q13m, "--r8", self.r8, "--pw05", self.pw05,
                    "--q409", self.q409, "--rcs", "0", "--out", out]
        try:
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = ck.main()
        finally:
            sys.argv = argv
        self.assertEqual(rc, 0)
        self.assertEqual(buf.getvalue().strip().splitlines()[-1], "PASS")
        self.assertTrue(math.isfinite(json.loads(Path(out).read_text())["quality"]["pooled_ratio"]))


if __name__ == "__main__":
    unittest.main()
