"""lq_p00_check (tools/q4/lq_p00_check.py): the P00 receipts pass when complete; A1 / A2 that do not repeat, runs that
disagree on their phases, a ledger with errors, a wrong loop receipt or a missing run line fail; the queue tail
deletes the traces only after a PASS with its receipt and table on disk (v3.0.212)."""
import json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "q4"))
import lq_p00_check as ck  # noqa: E402

QUEUE = Path(__file__).resolve().parents[1] / "tools" / "q4" / "lq_p00_queue.sh"
NAMES = ("prefill", "decode", "warm", "verify_1", "verify_2", "verify_3", "verify_5", "verify_8", "commit")


def phases(scale, draft=False):
    out = []
    for n in NAMES[:2] + (("propose",) if draft else ()) + NAMES[2:]:
        rows = 128 if n == "prefill" else (int(n.split("_")[1]) if n.startswith("verify") else (8 if n in ("commit", "warm") else (7 if n == "propose" else 1)))
        out.append({"name": n, "rows": rows, "tokens": 64, "launches": 8, "wall_ms": 64 * scale * (1 + rows / 8)})
    return out


def make(q):
    lines = []
    for c, (ctx, t, dr) in ck.CONFIGS.items():
        for r, s in (("A1", 1.0), ("A2", 1.01), ("B", 1.3)):
            j = {"prompt_tokens": ck.PROMPT[ctx], "visits": ck.VISITS[t], "loop": None if t == 1 else {"passes": t}, "memory": {"ledger_match": True, "used": []},
                 "phases": phases(s, dr), "host_rss_kb": {"peak": 1}, "capacity": 64, "snapshot_bytes": 1, "draft": {"block": 8} if dr else None}
            Path(q, "%s_%s.json" % (r, c)).write_text(json.dumps(j))
            lines.append("2026-12-06T00:00:00Z %s %s rc=0 [x]: ok" % (r, c))
        led = {"errors": [], "phases": [{"busy_share": 0.6, "idle_ms": 4.0, "kernels": 800 * 8, "classes_ms": {"gemv_bf16": 8.0 * (1 + i), "hc": 1.0}} for i in range(len(NAMES) + dr)]}
        Path(q, "L_%s.json" % c).write_text(json.dumps(led))
        lines.append("2026-12-06T00:00:00Z ledger %s rc=0: OK" % c)
    Path(q, "STATUS").write_text("\n".join(lines) + "\n")


class Check(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.q = self.tmp.name
        make(self.q)

    def tearDown(self):
        self.tmp.cleanup()

    def edit(self, name, fn):
        p = Path(self.q, name)
        j = json.loads(p.read_text())
        fn(j)
        p.write_text(json.dumps(j))

    def test_legal_passes(self):
        r = ck.check(self.q, "0")
        self.assertEqual(r["verdict"], "PASS", {c: v["errors"] for c, v in r["configs"].items()})
        v5 = r["configs"]["l3"]["phases"][6]
        self.assertEqual(v5["name"], "verify_5")
        self.assertAlmostEqual(v5["profiled"]["class_vs_verify_1"]["gemv_bf16"], 7 / 4)
        self.assertEqual(r["configs"]["s1d"]["phases"][2]["name"], "propose")
        self.assertIn("| s1 | decode | 1 |", ck.table(r))
        self.assertEqual(ck.check(self.q, "1")["verdict"], "FAIL")

    def test_not_repeating(self):
        self.edit("A2_s2.json", lambda j: j["phases"][1].update(wall_ms=j["phases"][1]["wall_ms"] * 1.2))
        r = ck.check(self.q, "0")
        self.assertEqual(r["verdict"], "FAIL")
        self.assertTrue(any(e.startswith("decode:") for e in r["configs"]["s2"]["errors"]))

    def test_warm_reported_not_gated(self):
        self.edit("A2_s2.json", lambda j: j["phases"][2].update(wall_ms=j["phases"][2]["wall_ms"] * 1.25))
        r = ck.check(self.q, "0")
        self.assertEqual(r["verdict"], "PASS")
        w = r["configs"]["s2"]["phases"][2]
        self.assertEqual(w["name"], "warm")
        self.assertGreater(w["repro"], ck.REPRO)

    def test_phases_disagree_and_receipts(self):
        for name, fn, c in (("B_l1.json", lambda j: j["phases"][2].update(rows=3), "l1"),
                            ("A1_l2.json", lambda j: j.update(loop=None), "l2"),
                            ("A2_s1.json", lambda j: j.update(visits=56), "s1"),
                            ("L_s3.json", lambda j: j.update(errors=["3 device segments for 9 phases"]), "s3"),
                            ("A1_l1d.json", lambda j: j.update(draft=None), "l1d"),
                            ("B_s1.json", lambda j: j.update(draft={"block": 8}), "s1"),
                            ("A2_l1.json", lambda j: j["phases"].pop(5), "l1")):
            self.tearDown()
            self.setUp()
            self.edit(name, fn)
            r = ck.check(self.q, "0")
            self.assertEqual(r["verdict"], "FAIL", name)
            self.assertTrue(r["configs"][c]["errors"], name)

    def test_missing_run_line(self):
        st = Path(self.q, "STATUS").read_text()
        Path(self.q, "STATUS").write_text(st.replace("ledger l2 rc=0", "ledger l2 rc=1"))
        self.assertEqual(ck.check(self.q, "0")["runs"]["nonzero"], ["ledger l2"])


class QueueTail(unittest.TestCase):
    def run_tail(self, verdict, receipt=True):
        lines = QUEUE.read_text().splitlines()
        a = next(i for i, x in enumerate(lines) if x.startswith('"$PY" -I "$CK"'))
        b = next(i for i in range(a, len(lines)) if lines[i] == "fi")
        d = tempfile.mkdtemp()
        try:
            for name in ("B_s1.nsys-rep", "B_s1.sqlite", "B_s1_cuda_gpu_trace.csv", "B_s1_cuda_api_trace.csv", "L_s1.json"):
                open(os.path.join(d, name), "w").close()
            stub = os.path.join(d, "stub.py")
            with open(stub, "w") as f:
                f.write("import os, sys\nout = sys.argv[sys.argv.index('--out') + 1]\n")
                if receipt:
                    f.write("open(out, 'w').write('{}')\nopen(os.path.join(os.path.dirname(out), 'ledger.md'), 'w').write('|')\n")
                f.write("print(%r)\nsys.exit(0 if %r == 'PASS' else 1)\n" % (verdict, verdict))
            script = 'log() { echo "$*" >> "$Q/STATUS"; }\nQ=%s; PY=%s; CK=%s; rcs=0\n%s\n' % (d, sys.executable, stub, "\n".join(lines[a:b + 1]))
            subprocess.run(["bash", "-c", script], check=True)
            return sorted(x for x in os.listdir(d) if x.startswith(("B_", "L_")))
        finally:
            shutil.rmtree(d)

    def test_pass_deletes_traces_keeps_ledgers(self):
        self.assertEqual(self.run_tail("PASS"), ["L_s1.json"])

    def test_fail_or_no_receipt_keeps(self):
        self.assertEqual(len(self.run_tail("FAIL")), 5)
        self.assertEqual(len(self.run_tail("PASS", receipt=False)), 5)


if __name__ == "__main__":
    unittest.main()
