"""q4_14a_check (tools/q4/q4_14a_check.py): legal receipts pass; each broken fact fails: an argmax selftest case missing,
an X file or an R file off its sha256, a host-greedy run or a GPU-greedy run off Q4-13's tokens or rounds, an MTP depth
off Q4-13M's C rounds, a wrong greedy field or commit mode, a missing, repeated or failed run line; a spec gain below 3%
on one prompt, or a slower plain decode, gives NO_BENEFIT; the gain is the median over the rounds (Q4-14a, v3.0.223)."""
import io, json, os, random, shutil, sys, tempfile, unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "q4"))
import q4_14a_check as ck  # noqa: E402
import lq_pw04_check as pw4  # noqa: E402

N = pw4.N
SELFTEST = "PASS  q4_argmax_rows       random 8 x 248320\nPASS  q4_argmax_rows       edges 7 x 5000\n132 / 132 cases passed\n"


def rounds_of(seed, n=3):
    rng = random.Random(seed)
    return [{"pos": 10 + i, "anchor": rng.randrange(99), "drafts": [rng.randrange(99) for _ in range(3)], "accepted": rng.randrange(4),
             "bonus": rng.randrange(99), "draft_ms": 1.0, "verify_ms": 2.0, "commit_ms": 0.5} for i in range(n)]


def spec(tokens, rounds, greedy, ms, plain_ms=10.0):
    j = {"commit_mode": "StateOnly", "gemv_shared": ck.SHARED, "plain": {"tokens": tokens, "steps": N - 1, "decode_ms": plain_ms * (N - 1)},
         "spec": {"tokens": tokens, "decode_ms": ms * (N - 1), "prefill_ms": 5.0, "rounds": rounds}}
    if greedy is not None:
        j["greedy"] = greedy
    return j


class Check(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.q, self.q13, self.q13m, self.r8 = (os.path.join(self.d, x) for x in ("q", "q13", "q13m", "r8"))
        for x in (self.q, self.q13, self.q13m, self.r8, os.path.join(self.d, "q", "X")):
            os.makedirs(x, exist_ok=True)
        rng = random.Random(3)
        Path(self.q, "K_selftest.log").write_text(SELFTEST)
        tr = {}
        for p in ck.X_PROMPTS:
            sh = {}
            for f in ("ref.f32", "txn.rows.f32", "gdn.rows.f32"):
                name = "%s.%s" % (p, f)
                Path(self.q, "X", name).write_bytes(bytes(rng.randrange(256) for _ in range(40)))
                sh[name] = pw4.sha(os.path.join(self.q, "X", name))
            tr["b_%s" % p] = {"sha256": sh}
        self.pw05 = os.path.join(self.d, "pw05.json")
        Path(self.pw05).write_text(json.dumps({"transaction": tr}))
        for p in pw4.R_PROMPTS:
            for e in pw4.R_FILES:
                b = bytes(rng.randrange(256) for _ in range(32))
                Path(self.q, "R_%s.%s" % (p, e)).write_bytes(b)
                Path(self.r8, "%s.%s" % (p, e)).write_bytes(b)
        self.tokens = {}
        for i, p in enumerate(ck.PROMPTS):
            tokens = self.tokens[p] = [rng.randrange(100) for _ in range(N)]
            rounds = rounds_of(i)
            Path(self.q13, "S_%s.json" % p).write_text(json.dumps({"plain": {"tokens": tokens}, "spec": {"rounds": rounds}}))
            c = [{"hnorm": h, "depth": d, "tokens": tokens, "equal_to_plain": True, "rounds": rounds_of(100 * i + 10 * d + len(h))}
                 for h in ("global", "stream") for d in ck.DEPTHS]
            Path(self.q13m, "C_%s.json" % p).write_text(json.dumps({"commit_mode": "StateOnly", "spec_runs": c}))
            Path(self.q, "H_%s.json" % p).write_text(json.dumps(spec(tokens, rounds, "host", 8.5)))
            m = {"greedy": "gpu", "commit_mode": "StateOnly", "mtp": {"depths": list(ck.DEPTHS), "hnorms": ["global"], "experts": "nvfp4"},
                 "plain": {"tokens": tokens}, "spec_runs": [r for r in c if r["hnorm"] == "global"]}
            Path(self.q, "M_%s.json" % p).write_text(json.dumps(m))
            for k in range(1, ck.ROUNDS + 1):
                Path(self.q, "S_%s_old_r%d.json" % (p, k)).write_text(json.dumps(spec(tokens, rounds, None, 8.0, 10.0)))
                Path(self.q, "S_%s_new_r%d.json" % (p, k)).write_text(json.dumps(spec(tokens, rounds, "gpu", 9.0 if k == 3 else 7.0, 9.5)))
        self.write_status(ck.run_names())

    def write_status(self, names, rc=lambda n: "0"):
        Path(self.q, "STATUS").write_text("".join("2026-12-06T00:00:00Z %s rc=%s peak 100 MiB: ok\n" % (n, rc(n)) for n in names) + "2026-12-06T00:00:00Z QUEUE_DONE\n")

    def tearDown(self):
        shutil.rmtree(self.d)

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
            self.assertAlmostEqual(r["gains"][p]["spec"]["median"], 1 - 7.0 / 8.0)
            self.assertAlmostEqual(r["gains"][p]["plain"]["median"], 0.05)
            self.assertLess(min(r["gains"][p]["spec"]["per_round"]), 0)
        self.assertEqual(r["runs"]["want"], len(ck.run_names()))

    def test_spec_gain_below_threshold_on_one_prompt(self):
        for k in range(1, ck.ROUNDS + 1):
            self.jedit("S_l_new_r%d.json" % k, lambda j: j["spec"].update(decode_ms=7.8 * (N - 1)))
        r = self.check()
        self.assertEqual(r["verdict"], "NO_BENEFIT")
        self.assertAlmostEqual(r["gains"]["l"]["spec"]["median"], 0.025)

    def test_plain_slower(self):
        for k in range(1, ck.ROUNDS + 1):
            self.jedit("S_a2_new_r%d.json" % k, lambda j: j["plain"].update(decode_ms=10.1 * (N - 1)))
        self.assertEqual(self.check()["verdict"], "NO_BENEFIT")

    def test_new_spec_tokens_differ(self):
        self.jedit("S_a1_new_r2.json", lambda j: j["spec"]["tokens"].__setitem__(5, 1000))
        self.assertFail("speed_runs")

    def test_new_rounds_differ(self):
        self.jedit("S_a3_new_r4.json", lambda j: j["spec"]["rounds"][1].update(accepted=9))
        self.assertFail("speed_runs")

    def test_greedy_field(self):
        self.jedit("S_a1_new_r1.json", lambda j: j.update(greedy="host"))
        self.assertFail("speed_runs")
        self.reset()
        self.jedit("S_a1_old_r1.json", lambda j: j.update(greedy="gpu"))
        self.assertFail("speed_runs")

    def test_commit_mode(self):
        self.jedit("S_l_old_r5.json", lambda j: j.update(commit_mode="Replay"))
        self.assertFail("speed_runs")

    def test_host_run(self):
        self.jedit("H_a2.json", lambda j: j["spec"]["rounds"][0].update(bonus=1000))
        self.assertFail("host")
        self.reset()
        self.jedit("H_l.json", lambda j: j.update(greedy="gpu"))
        self.assertFail("host")
        self.reset()
        os.remove(os.path.join(self.q, "H_a1.json"))
        self.assertFail("host")

    def test_mtp_run(self):
        self.jedit("M_a1.json", lambda j: j["spec_runs"][2]["rounds"][0].update(accepted=7))
        self.assertFail("mtp")
        self.reset()
        self.jedit("M_a3.json", lambda j: j["spec_runs"][4].update(equal_to_plain=False))
        self.assertFail("mtp")
        self.reset()
        self.jedit("M_l.json", lambda j: j["mtp"].update(hnorms=["global", "stream"]))
        self.assertFail("mtp")
        self.reset()
        self.jedit("M_a2.json", lambda j: j.update(spec_runs=j["spec_runs"][:4]))
        self.assertFail("mtp")

    def test_x_sha(self):
        Path(self.q, "X", "l.gdn.rows.f32").write_bytes(b"other")
        self.assertFail("txn")
        self.reset()
        os.remove(os.path.join(self.q, "X", "s.txn.rows.f32"))
        self.assertFail("txn")
        self.reset()
        j = json.loads(Path(self.pw05).read_text())
        del j["transaction"]["b_s"]["sha256"]["s.ref.f32"]
        Path(self.pw05).write_text(json.dumps(j))
        self.assertFail("txn")

    def test_r_sha(self):
        Path(self.q, "R_p2.stepwise.f32").write_bytes(b"other")
        self.assertFail("regression")

    def test_selftest(self):
        Path(self.q, "K_selftest.log").write_text(SELFTEST.split("\n", 1)[1])
        self.assertFail("kernel")
        self.reset()
        Path(self.q, "K_selftest.log").write_text(SELFTEST + "FAIL  q4_rep_rows  x\n")
        self.assertFail("kernel")

    def test_runs(self):
        names = ck.run_names()
        self.write_status(names[:-1])
        self.assertFail("runs")
        self.write_status(names + names[-1:])
        self.assertFail("runs")
        self.write_status(names, lambda n: "1" if n == "M a2" else "0")
        self.assertFail("runs")
        self.write_status(names + ["S a1 new r6"])
        self.assertFail("runs")
        self.write_status(names)
        r = self.check("1")
        self.assertEqual(r["verdict"], "FAIL")
        self.assertTrue(r["errors"]["runs"])

    def test_missing_speed_receipt(self):
        os.remove(os.path.join(self.q, "S_a2_old_r3.json"))
        r = self.check()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertIsNone(r["gains"])

    def test_main_receipt(self):
        out = os.path.join(self.d, "q14a.json")
        argv = sys.argv
        sys.argv = ["q4_14a_check.py", self.q, "--q13", self.q13, "--q13m", self.q13m, "--r8", self.r8, "--pw05", self.pw05, "--rcs", "0", "--out", out]
        try:
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = ck.main()
        finally:
            sys.argv = argv
        self.assertEqual(rc, 0)
        self.assertEqual(buf.getvalue().strip().splitlines()[-1], "PASS")
        self.assertEqual(json.loads(Path(out).read_text())["verdict"], "PASS")
        self.assertFalse(os.path.exists(out + ".tmp"))


if __name__ == "__main__":
    unittest.main()
