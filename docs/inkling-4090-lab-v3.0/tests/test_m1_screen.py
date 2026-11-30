import contextlib, io, json, pathlib, sys, tempfile, unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "tools" / "m1"))
import m1_screen as S  # noqa: E402


def run(d, name, seed, ce, steps=(100, 200, 300), acc=0.95, ks=(3, 4), n_steps=300, extra=None):
    ev = [{"step": s, "by_k": {str(k): {"acc": acc if s >= acc_step(ce, s) else 0.1, "ce": ce} for k in ks}} for s in steps]
    rec = {"status": "ok", "args": {"seed": seed, "steps": n_steps, **(extra or {})}, "updates": n_steps, "processed_tokens": 10, "planned_tokens": 10,
           "train_seconds": 1.0, "log": [[0, 1.0, 1.0, 0.0, 0.0]], "evals": ev}
    pathlib.Path(d, "%s_s%d.json" % (name, seed)).write_text(json.dumps(rec))


def acc_step(ce, s):
    return 0 if ce < 0.5 else 10 ** 9


class ScreenTest(unittest.TestCase):
    def test_signflip_exact(self):
        self.assertEqual(S.signflip([-1.0] * 8), 1 / 256)                  # every seed better: the observed is the extreme
        self.assertEqual(S.signflip([1.0] * 8), 1.0)
        self.assertAlmostEqual(S.signflip([-1.0, 1.0]), 0.75)               # one of two better: p(mean <= 0) over 4 signs = 3/4
        self.assertIsNone(S.signflip([]))

    def test_holm(self):
        p = S.holm([0.01, 0.04, 0.03])
        self.assertEqual([round(x, 4) for x in p], [0.03, 0.06, 0.06])   # 3*0.01, then max(0.03, 2*0.03), max(0.06, 1*0.04)

    def test_pass_and_fail(self):
        with tempfile.TemporaryDirectory() as d:
            for s in range(8):
                run(d, "base", s, 1.0 + 0.01 * s)
                run(d, "better", s, 0.4)
                run(d, "same", s, 1.0 + 0.01 * s)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = S.main(["--seeds", "0-7", "--base", d + "/base_s*.json", "--arm", "better=" + d + "/better_s*.json", "--arm", "same=" + d + "/same_s*.json",
                             "--json", d + "/out.json"])
            out = buf.getvalue()
            self.assertEqual(rc, 0)
            self.assertIn("better", out)
            j = json.loads(pathlib.Path(d + "/out.json").read_text())["arms"]
            self.assertTrue(j["better"]["pass"])
            self.assertFalse(j["same"]["pass"])            # equal CE: not significant, and not faster

    def test_bad_file_blocks_pass(self):
        with tempfile.TemporaryDirectory() as d:
            for s in range(8):
                run(d, "base", s, 1.0)
                run(d, "better", s, 0.4)
            pathlib.Path(d, "better_s3.json").write_text('{"status": "failed"}')
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                rc = S.main(["--seeds", "0-7", "--base", d + "/base_s*.json", "--arm", "better=" + d + "/better_s*.json"])
            self.assertEqual(rc, 1)
            self.assertIn("REJECTED: 1 file", buf.getvalue())

    def test_different_eval_steps_are_refused(self):
        with tempfile.TemporaryDirectory() as d:
            for s in range(2):
                run(d, "base", s, 1.0)
                run(d, "arm", s, 0.4, steps=(50, 200, 300))   # accepted by m1_check, but not the baseline's evaluation steps
            with self.assertRaisesRegex(SystemExit, "different evaluation steps"):
                S.main(["--seeds", "0-1", "--base", d + "/base_s*.json", "--arm", "a=" + d + "/arm_s*.json"])

    def test_missing_planned_seed_is_refused_not_dropped(self):
        with tempfile.TemporaryDirectory() as d:
            for s in range(8):
                run(d, "base", s, 1.0)
                if s != 5:
                    run(d, "arm", s, 0.4)
            args = ["--base", d + "/base_s*.json", "--arm", "a=" + d + "/arm_s*.json"]
            with self.assertRaisesRegex(SystemExit, r"missing \[5\]"):
                S.main(["--seeds", "0-7"] + args)
            with self.assertRaisesRegex(SystemExit, r"unplanned seeds \[5, 6, 7\]"):
                S.main(["--seeds", "0-4"] + args)

    def test_different_arguments_are_refused(self):
        with tempfile.TemporaryDirectory() as d:
            for s in range(2):
                run(d, "base", s, 1.0)
                run(d, "arm", s, 0.4, extra={"queries": 16})
            args = ["--seeds", "0-1", "--base", d + "/base_s*.json", "--arm", "a=" + d + "/arm_s*.json"]
            with self.assertRaisesRegex(SystemExit, "queries"):
                S.main(args)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(S.main(args + ["--vary", "arm,out,queries"]), 0)


if __name__ == "__main__":
    unittest.main()
