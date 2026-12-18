"""lq_pw04_check (tools/q4/lq_pw04_check.py): complete PW04 receipts with a 3% gain on every prompt pass and name the
default (ties within 1% go to the larger min_n); no gain is NO_BENEFIT; a token, round, setting, R sha256, selftest or
kbench difference or a missing run line fails; the queue tail deletes R's f32 only after a PASS (v3.0.214)."""
import json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "q4"))
import lq_pw04_check as ck  # noqa: E402

QUEUE = Path(__file__).resolve().parents[1] / "tools" / "q4" / "lq_pw04_queue.sh"
SELFTEST = "".join("PASS  astral_gemv_bf16_x (shared rows) case %d max_scaled_err=0\n" % i for i in range(ck.SHARED_CASES))
SELFTEST += "PASS  astral_gemv_bf16 (launch-invariant) n64 k2048\n130 / 130 cases passed\n"


def rounds(p):
    return [{"pos": 50 + 6 * i, "anchor": i, "drafts": [i] * 7, "accepted": i % 8, "bonus": 7 + i, "draft_ms": 9.0, "verify_ms": 30.0, "commit_ms": 10.0}
            for i in range(30)]


class Fixture(unittest.TestCase):
    speed = {"off": 10.0, "4096": 7.0, "2048": 6.98}

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.q, self.r8, self.q13 = (os.path.join(self.d, x) for x in ("q", "r8", "q13"))
        for x in (self.q, self.r8, self.q13):
            os.mkdir(x)
        lines = []
        Path(self.q, "K_selftest.log").write_text(SELFTEST)
        lines.append("K selftest")
        for s in ck.SLOTS:
            Path(self.q, "K_kb%d.log" % s).write_text("bf16 shared n248320 k2048 slots%d B8: bitwise true | nonzero 1 of 1 | CHECKS PASS\n"
                                                      "  base   %d.0 us (1 GB/s)\n  shared 1100.0 us (1 GB/s)\n" % (s, 1069 * s))
            lines.append("K kb%d" % s)
        for p in ck.R_PROMPTS:
            Path(self.q, "R_%s.json" % p).write_text(json.dumps({"gemv_shared": [8, 0]}))
            for f in ck.R_FILES:
                Path(self.q, "R_%s.%s" % (p, f)).write_bytes(p.encode() + f.encode())
                Path(self.r8, "%s.%s" % (p, f)).write_bytes(p.encode() + f.encode())
            lines.append("R %s" % p)
        for p in ck.PROMPTS:
            toks = list(range(ck.N))
            Path(self.q13, "S_%s.json" % p).write_text(json.dumps({"plain": {"tokens": toks}, "spec": {"rounds": rounds(p)}}))
            for k in range(1, ck.ROUNDS + 1):
                for a, setting in ck.ARMS.items():
                    t = self.speed[a] * (1 + 0.001 * k)
                    j = {"gemv_shared": setting, "plain": {"tokens": toks, "steps": ck.N - 1, "decode_ms": 10.0 * (ck.N - 1)},
                         "spec": {"tokens": toks, "decode_ms": t * (ck.N - 1), "prefill_ms": 80.0, "rounds": rounds(p)}}
                    Path(self.q, "S_%s_%s_r%d.json" % (p, a, k)).write_text(json.dumps(j))
                    lines.append("S %s %s r%d" % (p, a, k))
        Path(self.q, "STATUS").write_text("".join("2026-12-06T00:00:00Z %s rc=0: ok\n" % x for x in lines))

    def tearDown(self):
        shutil.rmtree(self.d)

    def check(self):
        return ck.check(self.q, self.r8, self.q13, "0")

    def edit(self, name, fn):
        p = Path(self.q, name)
        j = json.loads(p.read_text())
        fn(j)
        p.write_text(json.dumps(j))


class Tie(Fixture):
    def test_legal_passes_tie_goes_to_larger_min_n(self):
        r = self.check()
        self.assertEqual(r["verdict"], "PASS", r["errors"])
        self.assertEqual(r["passing_arms"], ["4096", "2048"])
        self.assertEqual(r["default"], "8:4096")
        self.assertAlmostEqual(r["gains"]["a1"]["4096"]["median"], 0.3, places=6)
        self.assertEqual(r["runs"]["want"], 1 + 4 + 3 + 60)

    def test_output_differences_fail(self):
        for name, fn, why in (("S_a2_2048_r3.json", lambda j: j["spec"]["tokens"].__setitem__(5, 99), "spec tokens"),
                              ("S_l_off_r1.json", lambda j: j["plain"]["tokens"].__setitem__(0, 7), "plain tokens"),
                              ("S_a1_4096_r5.json", lambda j: j["spec"]["rounds"][3].update(accepted=7), "rounds"),
                              ("S_a3_4096_r2.json", lambda j: j.update(gemv_shared=[1, 0]), "gemv_shared"),
                              ("R_p2.json", lambda j: j.update(gemv_shared=[1, 0]), "gemv_shared")):
            self.tearDown()
            self.setUp()
            self.edit(name, fn)
            r = self.check()
            self.assertEqual(r["verdict"], "FAIL", name)
            self.assertTrue(any(why in e for e in r["errors"]["output"] + r["errors"]["regression"]), name)

    def test_r_sha_and_kernel_fail(self):
        Path(self.q, "R_p3.layers.f32").write_bytes(b"x")
        self.assertEqual(self.check()["verdict"], "FAIL")
        self.tearDown()
        self.setUp()
        Path(self.q, "K_selftest.log").write_text(SELFTEST.replace("PASS", "FAIL", 1))
        self.assertTrue(self.check()["errors"]["kernel"])
        self.tearDown()
        self.setUp()
        Path(self.q, "K_kb5.log").write_text(Path(self.q, "K_kb5.log").read_text().replace("bitwise true", "bitwise false"))
        self.assertEqual(self.check()["verdict"], "FAIL")

    def test_missing_run_line(self):
        st = Path(self.q, "STATUS").read_text()
        Path(self.q, "STATUS").write_text(st.replace("S a2 off r4 rc=0", "S a2 off r4 rc=98"))
        r = self.check()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertEqual(r["runs"]["nonzero"], ["S a2 off r4"])


class Faster2048(Fixture):
    speed = {"off": 10.0, "4096": 7.0, "2048": 6.8}

    def test_clear_winner(self):
        self.assertEqual(self.check()["default"], "8:2048")


class OneArm(Fixture):
    speed = {"off": 10.0, "4096": 9.8, "2048": 9.0}

    def test_only_one_arm_passes(self):
        r = self.check()
        self.assertEqual((r["verdict"], r["passing_arms"], r["default"]), ("PASS", ["2048"], "8:2048"))


class NoGain(Fixture):
    speed = {"off": 10.0, "4096": 9.8, "2048": 9.9}

    def test_no_benefit(self):
        r = self.check()
        self.assertEqual((r["verdict"], r["default"]), ("NO_BENEFIT", None))


class QueueTail(unittest.TestCase):
    def run_tail(self, verdict, rc):
        lines = QUEUE.read_text().splitlines()
        a = next(i for i, x in enumerate(lines) if x.startswith('"$PY" -I "$CK"'))
        b = next(i for i in range(a, len(lines)) if lines[i] == "fi")
        d = tempfile.mkdtemp()
        try:
            for name in ("R_p1.logits.f32", "R_p2.layers.f32", "R_p1.json", "S_a1_off_r1.json"):
                open(os.path.join(d, name), "w").close()
            stub = os.path.join(d, "stub.py")
            with open(stub, "w") as f:
                f.write("import sys\nout = sys.argv[sys.argv.index('--out') + 1]\nopen(out, 'w').write('{}')\n")
                f.write("print(%r)\nsys.exit(%d)\n" % (verdict, rc))
            script = 'log() { echo "$*" >> "$Q/STATUS"; }\nQ=%s; PY=%s; CK=%s; R8=x; Q13=x; rcs=0\n%s\n' % (d, sys.executable, stub, "\n".join(lines[a:b + 1]))
            subprocess.run(["bash", "-c", script], check=True)
            return sorted(x for x in os.listdir(d) if x.startswith(("R_", "S_")))
        finally:
            shutil.rmtree(d)

    def test_pass_deletes_r_f32_only(self):
        self.assertEqual(self.run_tail("PASS", 0), ["R_p1.json", "S_a1_off_r1.json"])

    def test_other_verdicts_keep(self):
        self.assertEqual(len(self.run_tail("NO_BENEFIT", 1)), 4)
        self.assertEqual(len(self.run_tail("FAIL", 1)), 4)
        self.assertEqual(len(self.run_tail("garbage", 0)), 4)


if __name__ == "__main__":
    unittest.main()
