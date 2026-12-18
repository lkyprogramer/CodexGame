"""lq_r00_ref_check (tools/q4/lq_r00_ref_check.py): the LQ-R00 real-weight receipts pass when legal, and each broken
fact fails: T1 not the trunk, anchor-only T2 not T1, a further pass touching pass 0, no loop effect, the s_hat control
equal, a wrong receipt field, a missing run line; the queue tail deletes control files only after a PASS (v3.0.199)."""
import array, json, os, random, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "q4"))
import lq_r00_ref_check as ck  # noqa: E402

ck.WIDTH = 4  # tiny streams; layer counts stay the release ones
N, V = 3, 7
QUEUE = Path(__file__).resolve().parents[1] / "tools" / "q4" / "lq_r00_queue.sh"


def floats(rng, n):
    return [rng.uniform(-2, 2) for _ in range(n)]


def b32(v):
    return array.array("f", v).tobytes()


def visits(rng, k):
    return [floats(rng, N * ck.WIDTH) for _ in range(k)]


def receipt(arm, ids, logits, nvis):
    pos = []
    for i in range(N):
        row = logits[i * V:(i + 1) * V]
        top = max(range(V), key=row.__getitem__)
        m = max(row)
        lse = m + __import__("math").log(sum(__import__("math").exp(x - m) for x in row))
        pos.append({"token": ids[i], "top": [[top, row[top]], [0, 0.0]], "logsumexp": lse,
                    "next_nll": (lse - row[ids[i + 1] % V]) if i + 1 < N else None})
    j = {"tokens": ids, "nonfinite": {"logits": 0, "layers": 0}, "layer_rms": [[1.0] * N] * nvis, "positions": pos}
    if arm != "r":
        t, ab, sh = ck.ARMS[arm]
        j.update(passes=t, ablation=ab, s_hat_mode=sh, core=list(ck.CORE), mixer_layers=ck.MIXERS, zero_lora_b=ck.ZERO_LORA_B, visit_layers=ck.order(t))
    return j


def make(q, ref, seed=1, status=True):
    rng = random.Random(seed)
    q, ref = Path(q), Path(ref)
    lines = []
    for pi, p in enumerate(ck.PROMPTS):
        ids = [10 * pi + k for k in range(N)]
        (ref / (p + ".ids")).write_text(" ".join(map(str, ids)) + "\n")
        base = visits(rng, ck.LAYERS)
        lg = floats(rng, N * V)
        extra = {t: visits(rng, 16 * (t - 1) + 12) for t in (2, 3)}
        runs = {"r": (lg, base), "t1": (lg, base),
                "a2": (lg, base[:28] + base[12:28] + base[28:]),
                "t2": (floats(rng, N * V), base[:28] + extra[2]),
                "t3": (floats(rng, N * V), base[:28] + extra[3]),
                "n3": (floats(rng, N * V), base[:28] + visits(rng, 44))}
        for a, (l, y) in runs.items():
            (q / ("%s_%s.logits.f32" % (p, a))).write_bytes(b32(l))
            (q / ("%s_%s.layers.f32" % (p, a))).write_bytes(b32([x for v in y for x in v]))
            (q / ("%s_%s.json" % (p, a))).write_text(json.dumps(receipt(a, ids, l, len(y))))
            lines.append("2026-12-06T00:00:00Z %s %s rc=0: ok" % (p, a))
        (ref / (p + ".logits.f32")).write_bytes(b32(lg))
        (ref / (p + ".layers.f32")).write_bytes(b32([x for v in base for x in v]))
    if status:
        (q / "STATUS").write_text("\n".join(lines) + "\n")


class Check(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.q, self.ref = os.path.join(self.tmp.name, "q"), os.path.join(self.tmp.name, "ref")
        os.makedirs(self.q)
        os.makedirs(self.ref)
        make(self.q, self.ref)

    def tearDown(self):
        self.tmp.cleanup()

    def v(self, rcs="0"):
        return ck.check(self.q, self.ref, "", rcs)

    def put(self, name, b):
        Path(self.q, name).write_bytes(b)

    def get(self, name):
        return Path(self.q, name).read_bytes()

    def test_legal_passes(self):
        r = self.v()
        self.assertEqual(r["verdict"], "PASS", r)
        self.assertEqual(r["prompts"]["p2"]["r_equals_refd"], {"logits": True, "layers": True})
        self.assertEqual(len(r["prompts"]["p1"]["vs_t1"]["t3"]["coda_delta_rel"]), 12)

    def test_t1_not_the_trunk(self):
        b = bytearray(self.get("p2_t1.layers.f32"))
        b[-1] ^= 1
        self.put("p2_t1.layers.f32", bytes(b))
        r = self.v()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertTrue(any(e.startswith("R1") for e in r["prompts"]["p2"]["errors"]))

    def test_anchor_only_pass_differs(self):
        w = 4 * N * ck.WIDTH
        b = bytearray(self.get("p1_a2.layers.f32"))
        b[30 * w] ^= 1  # visit 30 = layer 14 of pass 1
        self.put("p1_a2.layers.f32", bytes(b))
        self.assertTrue(any("repeat pass 0" in e for e in self.v()["prompts"]["p1"]["errors"]))
        make(self.q, self.ref)
        self.put("p1_a2.logits.f32", self.get("p1_t2.logits.f32"))
        self.assertTrue(any("anchor-only T2 logits" in e for e in self.v()["prompts"]["p1"]["errors"]))

    def test_pass_zero_touched_and_no_effect(self):
        w = 4 * N * ck.WIDTH
        b = bytearray(self.get("p3_t3.layers.f32"))
        b[20 * w] ^= 1
        self.put("p3_t3.layers.f32", bytes(b))
        self.assertTrue(any("before the second pass" in e for e in self.v()["prompts"]["p3"]["errors"]))
        make(self.q, self.ref)
        self.put("p3_t3.logits.f32", self.get("p3_t1.logits.f32"))
        self.assertTrue(any("unchanged" in e for e in self.v()["prompts"]["p3"]["errors"]))

    def test_s_hat_control_equal(self):
        self.put("p2_n3.logits.f32", self.get("p2_t3.logits.f32"))
        self.assertTrue(any(e.startswith("N:") for e in self.v()["prompts"]["p2"]["errors"]))

    def test_receipt_fields(self):
        for k, val in (("passes", 2), ("zero_lora_b", 201), ("s_hat_mode", "rms_match"), ("visit_layers", ck.order(2))):
            make(self.q, self.ref)
            j = json.loads(self.get("p1_n3.json"))
            j[k] = val
            self.put("p1_n3.json", json.dumps(j).encode())
            self.assertEqual(self.v()["verdict"], "FAIL", k)
        make(self.q, self.ref)
        j = json.loads(self.get("p3_t2.json"))
        j["tokens"] = j["tokens"][::-1]
        self.put("p3_t2.json", json.dumps(j).encode())
        self.assertEqual(self.v()["verdict"], "FAIL")
        make(self.q, self.ref)
        self.put("p1_t3.layers.f32", self.get("p1_t3.layers.f32")[:-4])
        self.assertEqual(self.v()["verdict"], "FAIL")

    def test_runs(self):
        self.assertEqual(self.v("1")["verdict"], "FAIL")
        st = Path(self.q, "STATUS")
        st.write_text(st.read_text().replace("p2 t3 rc=0", "p2 t3 rc=124"))
        self.assertEqual(self.v()["verdict"], "FAIL")
        make(self.q, self.ref)
        st.write_text("".join(l + "\n" for l in st.read_text().splitlines() if " p1 n3 " not in l))
        self.assertEqual(self.v()["verdict"], "FAIL")


def tail_script():
    src = QUEUE.read_text()
    i = src.index("# The verdict is the strict check's alone")
    return 'set -u\nlog() { echo "$*" >> "$Q/STATUS"; }\ng() { :; }\n' + src[i:]


@unittest.skipUnless(shutil.which("bash"), "needs bash")
class QueueTail(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.lab = self.tmp.name
        self.q, self.ref = os.path.join(self.lab, "q"), os.path.join(self.lab, "ref")
        os.makedirs(self.q)
        os.makedirs(self.ref)
        os.makedirs(os.path.join(self.lab, "runs", "q4"))
        # The test reuses the module with a tiny width: a wrapper sets it before running the checker.
        self.ck = os.path.join(self.lab, "ck.py")
        Path(self.ck).write_text("import sys\nsys.path.insert(0, %r)\nimport lq_r00_ref_check as c\nc.WIDTH = 4\nsys.exit(c.main())\n" % os.path.dirname(ck.__file__))

    def tearDown(self):
        self.tmp.cleanup()

    def run_tail(self, rcs="0", status=True):
        make(self.q, self.ref, status=status)
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "Q": self.q, "RD": self.ref, "P0": "", "rcs": rcs, "PY": sys.executable,
               "CK": self.ck, "LAB": self.lab}
        subprocess.run(["bash", "-c", tail_script()], env=env, check=True, capture_output=True, timeout=300)
        here = sorted(x for x in os.listdir(self.q) if x.endswith(".f32"))
        moved = [d for d in os.listdir(os.path.join(self.lab, "runs", "q4")) if d.startswith("lqref_")]
        return here, moved, Path(self.q, "STATUS").read_text()

    def test_pass_deletes_controls_and_keeps_the_oracle(self):
        here, moved, status = self.run_tail()
        self.assertEqual(here, [])
        self.assertEqual(len(moved), 1)
        kept = sorted(os.listdir(os.path.join(self.lab, "runs", "q4", moved[0])))
        self.assertEqual([x for x in kept if x.endswith(".f32")], sorted("%s_%s.%s.f32" % (p, a, k) for p in ck.PROMPTS for a in ("t2", "t3") for k in ("layers", "logits")))
        self.assertIn("r00.json", kept)
        self.assertIn("RESULT LQ-R00 math reference verdict PASS", status)

    def test_fail_keeps_everything(self):
        for kw in ({"rcs": "1"}, {"status": False}):
            self.tearDown(); self.setUp()
            here, moved, status = self.run_tail(**kw)
            self.assertEqual((len(here), moved), (3 * 6 * 2, []), kw)
            self.assertIn("verdict FAIL", status, kw)


if __name__ == "__main__":
    unittest.main()
