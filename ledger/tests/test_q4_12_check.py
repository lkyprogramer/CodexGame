"""q4_12_check (tools/q4/q4_12_check.py): Q4-12 receipts pass when legal; each broken fact fails: a transaction row that
differs, a receipt flag that lies, a fault arm that is not caught, a round off the plan, a wrong draft, a regression
sha256, a missing run line, the long prompt in the dense range; the queue tail deletes the f32 only after a PASS."""
import array, json, os, random, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "q4"))
import q4_12_check as ck  # noqa: E402

ck.VOCAB = 11
ck.PROMPTS = {"s": 3, "l": 5}
ck.SPARSE_FROM = 2
QUEUE = Path(__file__).resolve().parents[1] / "tools" / "q4" / "q4_12_queue.sh"
SETUP = "import q4_12_check as c\nc.VOCAB = 11\nc.PROMPTS = {'s': 3, 'l': 5}\nc.SPARSE_FROM = 2\n"


def b32(v):
    return array.array("f", v).tobytes()


def make_prompt(q, p, n, rng, faults_caught=True, lie=False, wrong_draft=False):
    V = ck.VOCAB
    pl = ck.plan()
    consumed = sum(j + 1 for _, j, rb in pl if not rb)
    nref = consumed + ck.KMAX + ck.TAIL + 2
    ref = [[rng.uniform(-3, 3) for _ in range(V)] for _ in range(nref)]
    g = [ck.argmax(r) for r in ref]
    ids = list(range(100, 100 + n))
    Path(q, p + ".ids").write_text(" ".join(map(str, ids)) + "\n")
    Path(q, p + ".ref.f32").write_bytes(b"".join(b32(r) for r in ref))
    arms = {}
    for arm, fault in ck.ARMS.items():
        rows_out, rounds, qq, differ = [], [], 0, 0
        for ri, (k, j, rb) in enumerate(pl):
            start = n + qq
            toks = [g[qq]] + [(g[qq + i] if wrong_draft else ck.second(ref[qq + i])) if i == j + 1 else g[qq + i] for i in range(1, k + 1)]
            rows = [list(ref[qq + 1 + i]) for i in range(k + 1)]
            if arm != "txn" and faults_caught and ri >= 3:
                rows = [[x + 0.5 for x in r] for r in rows]
            eq = [b32(rows[i]) == b32(ref[qq + 1 + i]) for i in range(j + 1)]
            differ += eq.count(False)
            acc = 0
            while acc < k and ck.argmax(rows[acc]) == toks[acc + 1]:
                acc += 1
            bonus = ck.argmax(rows[acc])
            rows_out += [b32(rows[i]) for i in range(j + 1)]
            end = start if rb else start + j + 1
            rounds.append({"start": start, "k": k, "j": j, "rollback": rb, "tokens": toks, "accepted": acc, "bonus": bonus,
                           "rows_equal": [True] * len(eq) if lie else eq, "committed": end, "verify_ms": 1.0 + k, "commit_ms": 2.0})
            if not rb:
                qq += j + 1
        tail_eq = []
        for _ in range(ck.TAIL):
            r = ref[qq + 1]
            rows_out.append(b32(r))
            tail_eq.append(True)
            qq += 1
        Path(q, "%s.%s.rows.f32" % (p, arm)).write_bytes(b"".join(rows_out))
        arms[arm] = {"fault": fault, "prefill_equal": True, "rounds": rounds, "tail_equal": tail_eq, "rows_differing": differ,
                     "nonfinite": 0, "pass": differ == 0, "end": n + qq}
    rec = {"prompt": ids, "kmax": ck.KMAX, "tail": ck.TAIL, "snapshot_bytes": 123, "arms": arms,
           "reference": {"rows": nref, "tokens": g, "step_seconds": 0.05}}
    Path(q, p + ".json").write_text(json.dumps(rec))


def make(q, r8, seed=3, status=True, **kw):
    rng = random.Random(seed)
    for p, n in ck.PROMPTS.items():
        make_prompt(q, p, n, rng, **kw)
    lines = []
    for p in ("p1", "p2", "p3"):
        for e in ck.R_FILES:
            b = bytes(rng.randrange(256) for _ in range(64))
            Path(q, "r_%s.%s" % (p, e)).write_bytes(b)
            Path(r8, "%s.%s" % (p, e)).write_bytes(b)
        lines.append("2026-12-06T00:00:00Z R %s rc=0: ok" % p)
    lines += ["2026-12-06T00:00:00Z T s rc=0: ok", "2026-12-06T00:00:00Z T l rc=0: ok"]
    if status:
        Path(q, "STATUS").write_text("\n".join(lines) + "\n")


class Check(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.q, self.r8 = os.path.join(self.tmp.name, "q"), os.path.join(self.tmp.name, "r8")
        os.makedirs(self.q)
        os.makedirs(self.r8)

    def tearDown(self):
        self.tmp.cleanup()

    def v(self, rcs="0"):
        return ck.check(self.q, self.r8, rcs)

    def test_legal_passes(self):
        make(self.q, self.r8)
        r = self.v()
        self.assertEqual(r["verdict"], "PASS", json.dumps(r["prompts"]["s"]["arms"]["txn"]["errors"]))
        a = r["prompts"]["l"]["arms"]
        self.assertGreater(a["txn"]["stale_commit"], 0)
        self.assertGreater(a["gdn"]["rows_differing"], 0)

    def test_txn_row_differs(self):
        make(self.q, self.r8)
        p = Path(self.q, "s.txn.rows.f32")
        b = bytearray(p.read_bytes())
        b[4 * ck.VOCAB * 20 + 1] ^= 1
        p.write_bytes(bytes(b))
        r = self.v()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertTrue(r["prompts"]["s"]["errors"])

    def test_receipt_flags_lie(self):
        make(self.q, self.r8, lie=True)
        r = self.v()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertTrue(any("flags differ" in e for e in r["prompts"]["l"]["errors"]))

    def test_fault_not_caught(self):
        make(self.q, self.r8, faults_caught=False)
        r = self.v()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertTrue(any("not caught" in e for e in r["prompts"]["s"]["errors"]))

    def test_round_off_plan_and_wrong_draft(self):
        make(self.q, self.r8)
        j = json.loads(Path(self.q, "s.json").read_text())
        del j["arms"]["txn"]["rounds"][5]
        Path(self.q, "s.json").write_text(json.dumps(j))
        self.assertEqual(self.v()["verdict"], "FAIL")
        make(self.q, self.r8, wrong_draft=True)
        self.assertEqual(self.v()["verdict"], "FAIL")

    def test_regression_runs_and_dense(self):
        make(self.q, self.r8)
        Path(self.r8, "p2.stepwise.f32").write_bytes(b"x")
        self.assertEqual(self.v()["verdict"], "FAIL")
        make(self.q, self.r8)
        self.assertEqual(self.v("1")["verdict"], "FAIL")
        st = Path(self.q, "STATUS")
        st.write_text(st.read_text().replace("T l rc=0", "T l rc=1"))
        self.assertEqual(self.v()["verdict"], "FAIL")
        make(self.q, self.r8)
        ck.SPARSE_FROM = 100
        try:
            self.assertEqual(self.v()["verdict"], "FAIL")
        finally:
            ck.SPARSE_FROM = 2


def tail_script():
    src = QUEUE.read_text()
    i = src.index("# The verdict is the strict check's alone")
    return 'set -u\nlog() { echo "$*" >> "$Q/STATUS"; }\ng() { :; }\n' + src[i:]


@unittest.skipUnless(shutil.which("bash"), "needs bash")
class QueueTail(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.q, self.r8 = os.path.join(self.tmp.name, "q"), os.path.join(self.tmp.name, "r8")
        os.makedirs(self.q)
        os.makedirs(self.r8)
        self.ck = os.path.join(self.tmp.name, "ck.py")
        Path(self.ck).write_text("import sys\nsys.path.insert(0, %r)\n%ssys.exit(c.main())\n" % (os.path.dirname(ck.__file__), SETUP))

    def tearDown(self):
        self.tmp.cleanup()

    def run_tail(self, rcs="0", **kw):
        make(self.q, self.r8, **kw)
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "Q": self.q, "R8": self.r8, "rcs": rcs, "PY": sys.executable, "CK": self.ck}
        subprocess.run(["bash", "-c", tail_script()], env=env, check=True, capture_output=True, timeout=600)
        return sorted(x for x in os.listdir(self.q) if x.endswith(".f32")), Path(self.q, "STATUS").read_text()

    def test_pass_deletes(self):
        here, status = self.run_tail()
        self.assertEqual(here, [])
        self.assertIn("verdict PASS", status)
        self.assertTrue(Path(self.q, "q12.json").stat().st_size > 0)

    def test_fail_keeps(self):
        for kw in ({"rcs": "1"}, {"faults_caught": False}):
            self.tearDown(); self.setUp()
            here, status = self.run_tail(**kw)
            self.assertEqual(len(here), 2 * (1 + 4) + 3 * 4, kw)
            self.assertIn("verdict FAIL", status, kw)


if __name__ == "__main__":
    unittest.main()
