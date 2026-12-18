"""lq_r02_check (tools/q4/lq_r02_check.py): the LQ-R02 receipts pass when legal, and each broken fact fails: a P0 file
that is not R01's (short or long), a fault arm no gate catches, a fault receipt naming another fault, a looped
transaction whose pass arm is not caught, a wrong loop receipt, snapshot bytes out of order, the trunk fingerprint, a
missing run line; an early EOS in a fault arm is waived and recorded; the queue tail deletes only after a PASS with its
receipt on disk (v3.0.211)."""
import array, hashlib, json, os, random, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "tools" / "q4"))
import test_lq_r01_check as t01  # noqa: E402
import test_q4_12_check as t12  # noqa: E402  (sets q4_12_check's small VOCAB / PROMPTS)
import lq_r02_check as ck  # noqa: E402

r01, q12 = ck.r01, ck.q12
QUEUE = HERE.parent / "tools" / "q4" / "lq_r02_queue.sh"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def perturb(path, visit, n, w):
    a = array.array("f", Path(path).read_bytes())
    for i in range(visit * n * w, (visit + 1) * n * w):
        a[i] += 1.0
    Path(path).write_bytes(a.tobytes())


def make(root):
    t01.make(root)
    q, rng = Path(root, "q"), random.Random(5)
    rec = {"verdict": "PASS", "prompts": {}, "long": {"sha256": {ck.L_STEM: {}}}}
    for p in r01.PROMPTS:
        rec["prompts"][p] = {"sha256": {"S_" + a: {e: sha(q / ("S_%s_%s.%s" % (p, a, e))) for e in r01.S_FILES} for a in r01.S_ARMS}}
    pre = "L_%s." % ck.L_STEM
    for f in os.listdir(q):
        if f.startswith(pre) and ck.L_FILE.match(f[len(pre):]):
            rec["long"]["sha256"][ck.L_STEM][f[len(pre):]] = sha(q / f)
    Path(root, "r01.json").write_text(json.dumps(rec))
    lines = ["2026-12-06T00:00:00Z S %s %s rc=0 peak 1 MiB: ok" % (p, a) for p in r01.PROMPTS for a in r01.S_ARMS]
    lines.append("2026-12-06T00:00:00Z L %s rc=0 peak 1 MiB: ok" % ck.L_STEM)
    for f in ck.FAULTS:
        for p in r01.PROMPTS:
            for t in (2, 3):
                stem = "N_%s_%s_t%d" % (f, p, t)
                for e in r01.S_FILES:
                    shutil.copy(q / ("S_%s_t%d.%s" % (p, t, e)), q / ("%s.%s" % (stem, e)))
                perturb(q / (stem + ".teacher.layers.f32"), 30, t01.N, t01.W)  # an extra-pass visit off the oracle
                j = json.loads((q / ("S_%s_t%d.json" % (p, t))).read_text())
                j["loop"]["fault"] = f
                (q / (stem + ".json")).write_text(json.dumps(j))
                lines.append("2026-12-06T00:00:00Z N %s %s t%d rc=0 peak 1 MiB: ok" % (f, p, t))
    saved = q12.ARMS
    q12.ARMS = ck.X_ARMS
    try:
        for t in ck.X_PASSES:
            d = q / ("x%d" % t)
            d.mkdir()
            for p, n in q12.PROMPTS.items():
                t12.make_prompt(d, p, n, rng)
                j = json.loads((d / (p + ".json")).read_text())
                j.update({"loop": {"passes": t}, "visits": ck.VISITS[t], "plan_fingerprint": "f%d" % t, "snapshot_bytes": ck.TRUNK_SNAPSHOT + t,
                          "memory": {"ledger_match": True}})
                (d / (p + ".json")).write_text(json.dumps(j))
                lines.append("2026-12-06T00:00:00Z X x%d %s rc=0 peak 1 MiB: ok" % (t, p))
    finally:
        q12.ARMS = saved
    r8 = Path(root, "r8")
    r8.mkdir()
    for p in ("p1", "p2", "p3"):
        for e in q12.R_FILES:
            b = bytes(rng.randrange(256) for _ in range(64))
            (q / ("r_%s.%s" % (p, e))).write_bytes(b)
            (r8 / ("%s.%s" % (p, e))).write_bytes(b)
        lines.append("2026-12-06T00:00:00Z R %s rc=0 peak 1 MiB: ok" % p)
    (q / "STATUS").write_text("\n".join(lines) + "\n")


class Check(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        for x in ("q", "o", "q00", "rd"):
            os.makedirs(os.path.join(self.root, x))
        make(self.root)
        self.q = Path(self.root, "q")

    def tearDown(self):
        self.tmp.cleanup()

    def v(self, rcs="0"):
        r = self.root
        return ck.check(str(self.q), os.path.join(r, "o"), os.path.join(r, "q00"), os.path.join(r, "rd"), os.path.join(r, "r01.json"),
                        os.path.join(r, "r8"), rcs, t01.CFG)

    def edit(self, name, fn):
        j = json.loads((self.q / name).read_text())
        fn(j)
        (self.q / name).write_text(json.dumps(j))

    def errors(self, r, part, key):
        return r[part][key]["errors"]

    def test_legal_passes(self):
        r = self.v()
        bad = {k: v["errors"] for part in ("p0", "n", "x") for k, v in r[part].items() if v.get("errors")}
        self.assertEqual(r["verdict"], "PASS", bad)
        self.assertEqual(r["n"]["rem_p1"]["caught"]["t2"][0], "S2")
        self.assertFalse(list(self.q.glob(".r02view_*")))
        self.assertEqual(self.v(rcs="1")["verdict"], "FAIL")

    def test_p0_file_not_r01s(self):
        b = bytearray((self.q / "S_p2_t3.stepwise.f32").read_bytes())
        b[0] ^= 1
        (self.q / "S_p2_t3.stepwise.f32").write_bytes(bytes(b))
        r = self.v()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertIn("P0: S_p2_t3.stepwise.f32 is not R01's file", self.errors(r, "p0", "p2"))

    def test_long_file_not_r01s(self):
        f = next(self.q.glob("L_t3_16.L47.out.f32"))
        b = bytearray(f.read_bytes())
        b[-1] ^= 1
        f.write_bytes(bytes(b))
        r = self.v()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertTrue(any("L47.out.f32" in e for e in r["p0"]["long"]["errors"]), r["p0"]["long"]["errors"])

    def test_fault_not_caught(self):
        shutil.copy(self.q / "S_p3_t3.teacher.layers.f32", self.q / "N_nomix_p3_t3.teacher.layers.f32")
        r = self.v()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertIn("nomix p3 t3: no gate catches it", self.errors(r, "n", "nomix_p3"))
        self.assertEqual(r["n"]["nomix_p3"]["caught"]["t2"], ["S2"])

    def test_fault_receipt_names_another_fault(self):
        self.edit("N_shared_p1_t2.json", lambda j: j["loop"].update(fault="rem"))
        r = self.v()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertTrue(any("names fault 'rem'" in e for e in self.errors(r, "n", "shared_p1")))

    def test_early_eos_in_a_fault_arm_is_waived(self):
        self.edit("N_norm_p2_t2.json", lambda j: j["generate"].update(ids=j["generate"]["ids"][:20]))
        r = self.v()
        self.assertEqual(r["verdict"], "PASS", self.errors(r, "n", "norm_p2"))
        self.assertEqual(r["n"]["norm_p2"]["eos_early"], {"t2": 20})

    def test_pass_arm_not_caught(self):
        d = self.q / "x3"
        shutil.copy(d / "s.txn.rows.f32", d / "s.pass.rows.f32")
        j = json.loads((d / "s.json").read_text())
        txn = j["arms"]["txn"]
        j["arms"]["pass"].update(rounds=txn["rounds"], tail_equal=txn["tail_equal"], rows_differing=0, end=txn["end"])
        (d / "s.json").write_text(json.dumps(j))
        r = self.v()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertTrue(any("SkipExtraPassRestore not caught" in e for e in r["x"]["x3_s"]["errors"]), r["x"]["x3_s"]["errors"])

    def test_loop_receipts(self):
        for name, fn, part, key in (("x2/l.json", lambda j: j.update(visits=72), "x", "x2_l"),
                                    ("x3/s.json", lambda j: j.update(plan_fingerprint=r01.TRUNK_FP), "x", "x3_s"),
                                    ("x2/s.json", lambda j: j["memory"].update(ledger_match=False), "x", "x2_s")):
            self.tearDown()
            self.setUp()
            self.edit(name, fn)
            r = self.v()
            self.assertEqual(r["verdict"], "FAIL", name)
            self.assertTrue(r[part][key]["errors"], name)

    def test_snapshot_bytes_order(self):
        for p in ("s", "l"):
            self.edit("x3/%s.json" % p, lambda j: j.update(snapshot_bytes=ck.TRUNK_SNAPSHOT + 1))
        r = self.v()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertTrue(r["x"]["receipts"]["errors"])

    def test_missing_run_line(self):
        st = (self.q / "STATUS").read_text()
        (self.q / "STATUS").write_text(st.replace("N unfolded p2 t3 rc=0", "N unfolded p2 t3 rc=1"))
        r = self.v()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertEqual(r["runs"]["nonzero"], ["N unfolded p2 t3"])
        (self.q / "STATUS").write_text(st.replace("2026-12-06T00:00:00Z X x3 l rc=0 peak 1 MiB: ok\n", ""))
        self.assertFalse(self.v()["runs"]["ok"])


class QueueTail(unittest.TestCase):
    """The queue's tail, cut from lq_r02_queue.sh and run in bash with a stub check: the f32 go only on PASS + receipt."""

    def tail(self):
        lines = QUEUE.read_text().splitlines()
        a = next(i for i, x in enumerate(lines) if x.startswith('"$PY" -I "$CK"'))
        b = next(i for i in range(a, len(lines)) if lines[i] == "fi")
        return "\n".join(lines[a:b + 1])

    def run_tail(self, verdict, receipt=True):
        d = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(d, "x2"))
            for name in ("S_p1_t2.logits.f32", "L_t3_16.L47.kept.u32", "x2/s.ref.f32", "q.json"):
                open(os.path.join(d, name), "wb").close()
            stub = os.path.join(d, "stub.py")
            with open(stub, "w") as f:
                f.write("import sys\nout = sys.argv[sys.argv.index('--out') + 1]\n")
                if receipt:
                    f.write("open(out, 'w').write('{}')\n")
                f.write("print(%r)\nsys.exit(0 if %r == 'PASS' else 1)\n" % (verdict, verdict))
            script = 'log() { echo "$*" >> "$Q/STATUS"; }\nQ=%s; PY=%s; CK=%s; O=x; B=x; RD=x; G=x; R8=x; rcs=0\n%s\n' % (d, sys.executable, stub, self.tail())
            subprocess.run(["bash", "-c", script], check=True)
            return sorted(str(p.relative_to(d)) for p in Path(d).rglob("*") if p.suffix in (".f32", ".u32"))
        finally:
            shutil.rmtree(d)

    def test_pass_with_receipt_deletes(self):
        self.assertEqual(self.run_tail("PASS"), [])

    def test_fail_keeps(self):
        self.assertEqual(len(self.run_tail("FAIL")), 3)

    def test_pass_without_receipt_keeps(self):
        self.assertEqual(len(self.run_tail("PASS", receipt=False)), 3)


if __name__ == "__main__":
    unittest.main()
