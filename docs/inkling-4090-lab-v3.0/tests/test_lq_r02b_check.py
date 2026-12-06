"""lq_r02b_check (tools/q4/lq_r02b_check.py): S5b passes a legal run and a near-tie flip with its jumps in the flip's
causal past, and each broken fact fails: the teacher-forced router off the CPU's, the free router off before the
first set difference, a jump with no set difference in its causal past (none at all, or one outside the cone), too
few positions before the flip, too large a loop effect; sets follow the kernel's tie rule; the whole check passes
legal receipts and fails a fault arm that S5b lets through, a file that is not R01's and a missing run line
(v3.0.216)."""
import array, hashlib, json, math, os, random, shutil, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "q4"))
import lq_r02b_check as ck  # noqa: E402

N, NV, W, E, K = 6, 4, 4, 6, 2
OK_EFF = (lambda m: (0.01, 0.01))


def base(seed=1):
    rng = random.Random(seed)
    cpu = [rng.uniform(-2, 2) for _ in range(NV * N * W)]
    free = [x + rng.uniform(-1e-6, 1e-6) for x in cpu]
    teach = [x + rng.uniform(-1e-6, 1e-6) for x in cpu]
    cr = []
    for _ in range(NV * N):
        perm = list(range(E))
        rng.shuffle(perm)
        cr += [-4.0 - 0.1 * perm[i] for i in range(E)]  # gaps of 0.1: no near ties
    gr = [x + rng.uniform(-1e-5, 1e-5) for x in cr]
    tr = [x + rng.uniform(-1e-5, 1e-5) for x in cr]
    return free, teach, cpu, gr, tr, cr


def run(free, teach, cpu, gr, tr, cr, eff=OK_EFF, min_clean=2):
    return ck.s5b(N, NV, W, E, K, free, teach, cpu, gr, tr, cr, eff, min_clean)


def ro(v, t):
    return (v * N + t) * E


def jump(free, cpu, v, t, rel=0.5):
    """free(v, t) off cpu(v, t) by rel times the visit's update."""
    o, ob = (v * N + t) * W, ((v - 1) * N + t) * W
    d = math.sqrt(sum((cpu[o + i] - cpu[ob + i]) ** 2 for i in range(W)))
    free[o] = cpu[o] + rel * d


def flip(gr, cr, tr, v, t):
    """CPU row (v, t): experts k-1 and k (in its order) a near tie (5e-5); the free run's swaps them (error 1e-4);
    the teacher-forced row is the CPU's."""
    o = ro(v, t)
    row = cr[o:o + E]
    idx = sorted(range(E), key=lambda e: (-row[e], e))
    a, b = idx[K - 1], idx[K]
    cr[o + b] = cr[o + a] - 5e-5
    gr[o + a], gr[o + b] = cr[o + a] - 5e-5, cr[o + a] + 5e-5
    tr[o:o + E] = cr[o:o + E]
    return a, b


class S5b(unittest.TestCase):
    def test_legal(self):
        e, info = run(*base())
        self.assertEqual(e, [])
        self.assertEqual((info["positions_used"], info["set_differences"], info["jumps"]), (N, 0, 0))
        self.assertIsNone(info["first_set_difference"])

    def test_near_tie_flip_and_its_cone(self):
        free, teach, cpu, gr, tr, cr = base()
        a, b = flip(gr, cr, tr, 2, 3)
        for v, t in ((2, 3), (3, 3), (2, 4), (3, 5)):
            jump(free, cpu, v, t)
        e, info = run(free, teach, cpu, gr, tr, cr)
        self.assertEqual(e, [])
        f = info["first_set_difference"]
        self.assertEqual((f["token"], f["visit"], f["gpu_only"], f["cpu_only"]), (3, 2, [b], [a]))
        self.assertAlmostEqual(f["cpu_margins"][0], 5e-5, places=9)
        self.assertTrue(f["teacher_set_is_cpu"])
        self.assertEqual((info["positions_used"], info["jumps"], info["unexplained_jumps"]), (3, 4, 0))

    def test_router_off_after_the_flip_is_allowed(self):
        free, teach, cpu, gr, tr, cr = base()
        flip(gr, cr, tr, 2, 3)
        for i in range(E):
            gr[ro(0, 4) + i] += 1e-2  # a uniform shift: the set stays
        e, _ = run(free, teach, cpu, gr, tr, cr)
        self.assertEqual(e, [])

    def test_teacher_router_off(self):
        free, teach, cpu, gr, tr, cr = base()
        for i in range(E):
            tr[ro(3, 5) + i] += 1e-2
        e, _ = run(free, teach, cpu, gr, tr, cr)
        self.assertTrue(any(x.startswith("S5b a") for x in e), e)

    def test_free_router_off_before_the_flip(self):
        free, teach, cpu, gr, tr, cr = base()
        flip(gr, cr, tr, 2, 3)
        for i in range(E):
            gr[ro(1, 1) + i] += 1e-2
        e, _ = run(free, teach, cpu, gr, tr, cr)
        self.assertTrue(any(x.startswith("S5b b") for x in e), e)
        free, teach, cpu, gr, tr, cr = base()
        flip(gr, cr, tr, 2, 3)
        for i in range(E):
            gr[ro(3, 3) + i] += 1e-2  # same token, later visit: inside the cone, allowed
        self.assertEqual(run(free, teach, cpu, gr, tr, cr)[0], [])

    def test_jump_without_a_set_difference(self):
        free, teach, cpu, gr, tr, cr = base()
        jump(free, cpu, 2, 4)
        e, info = run(free, teach, cpu, gr, tr, cr)
        self.assertTrue(any(x.startswith("S5b c") for x in e), e)
        self.assertEqual(info["unexplained_jumps"], 1)

    def test_jump_outside_the_cone(self):
        free, teach, cpu, gr, tr, cr = base()
        flip(gr, cr, tr, 2, 3)
        jump(free, cpu, 1, 4)  # later token, earlier visit: not in the flip's causal past
        e, _ = run(free, teach, cpu, gr, tr, cr)
        self.assertTrue(any(x.startswith("S5b c") for x in e), e)

    def test_flip_too_early(self):
        free, teach, cpu, gr, tr, cr = base()
        flip(gr, cr, tr, 2, 1)
        e, info = run(free, teach, cpu, gr, tr, cr)
        self.assertTrue(any(x.startswith("S5b d") for x in e), e)
        self.assertEqual(info["positions_used"], 1)

    def test_effect(self):
        e, _ = run(*base(), eff=lambda m: (0.2, 0.01))
        self.assertTrue(any(x.startswith("S5b d") for x in e), e)

    def test_ties_go_to_the_lower_expert(self):
        self.assertEqual(ck.top([1.0, 2.0, 2.0, 0.0], 1)[0], frozenset([1]))
        self.assertEqual(ck.top([0.0, 2.0, 1.0, 1.0], 2)[0], frozenset([1, 2]))


# The whole check on small dims: 3 tokens, width 4, 6 experts, top 2, vocab 7.
CFG = {"width": 4, "experts": 6, "top_k": 2, "min_clean": 2}
n, VOC = 3, 7


def b32(v):
    return array.array("f", v).tobytes()


def b64(v):
    return array.array("d", v).tobytes()


def sha(b):
    return hashlib.sha256(b).hexdigest()


def positions(nll):
    return [{"next_nll": x} for x in nll] + [{"next_nll": None}]


class Check(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        d = self.d
        self.q, self.o, self.q00, self.rd = (os.path.join(d, x) for x in ("q", "o", "q00", "rd"))
        for x in (self.q, self.o, self.q00, self.rd):
            os.mkdir(x)
        rng = random.Random(7)
        ids = [5, 6, 2]
        r00 = {"verdict": "PASS", "prompts": {}}
        rec = {"verdict": "PASS", "prompts": {}}
        rec2 = {"verdict": "PASS", "n": {}}
        st = []
        self.near = {}
        for p in ("p1", "p2", "p3"):
            with open(os.path.join(self.rd, p + ".ids"), "w") as f:
                f.write(" ".join(map(str, ids)))
            c1 = [rng.uniform(-3, 3) for _ in range(n * VOC)]
            c1n = [rng.uniform(1, 3) for _ in range(n - 1)]
            self.put(self.rd, p + ".logits.f32", b32(c1))
            with open(os.path.join(self.q00, p + "_t1.json"), "w") as f:
                json.dump({"positions": positions(c1n)}, f)
            r00["prompts"][p] = {"sha256": {"t1": {"logits": sha(b32(c1))}}}
            rec["prompts"][p] = {"sha256": {}}
            g1 = [x + 1e-6 for x in c1]
            t1 = {"logits.f32": b32(g1), "layers.f32": b"l", "stepwise.f32": b32(g1), "teacher.layers.f32": b"t"}
            for e, b in t1.items():
                self.put(self.q, "B_%s_t1.%s" % (p, e), b)
            self.jput("B_%s_t1.json" % p, {"tokens": ids, "positions": positions(c1n)})
            rec["prompts"][p]["sha256"]["S_t1"] = {e: sha(b) for e, b in t1.items()}
            st.append("B %s t1" % p)
            for t in (2, 3):
                nv = ck.VISITS[t]
                cl = [x + rng.uniform(0.5, 1.0) for x in c1]
                cn = [x + rng.uniform(0.1, 0.5) for x in c1n]
                cly = [rng.uniform(-2, 2) for _ in range(nv * n * 4)]
                cr, perm0 = [], None
                for _ in range(nv * n):
                    perm = list(range(6))
                    rng.shuffle(perm)
                    perm0 = perm0 or perm
                    cr += [-4.0 - 0.1 * perm[i] for i in range(6)]
                a, b = perm0.index(1), perm0.index(2)  # row (visit 0, token 0): its 2nd and 3rd experts a near tie
                cr[b] = cr[a] - 5e-5
                self.near[(p, t)] = (a, b)
                self.put(self.q, "C_%s_t%d.logits.f32" % (p, t), b32(cl))
                self.put(self.q, "C_%s_t%d.layers.f32" % (p, t), b32(cly))
                self.put(self.q, "C_%s_t%d.router.f64" % (p, t), b64(cr))
                self.jput("C_%s_t%d.json" % (p, t), {"tokens": ids, "positions": positions(cn), "router": {"visits": nv, "experts": 6, "top_k": 2}})
                r00["prompts"][p]["sha256"]["t%d" % t] = {"logits": sha(b32(cl)), "layers": sha(b32(cly))}
                st.append("C %s t%d" % (p, t))
                gl = [x + 1e-6 for x in cl]
                gr = [x + 1e-6 for x in cr]
                files = {"logits.f32": b32(gl), "layers.f32": b32([x + 1e-7 for x in cly]), "stepwise.f32": b32(gl),
                         "teacher.layers.f32": b32(cly), "router.f32": b32(gr), "teacher.router.f32": b32(gr)}
                self.gput("B_%s_t%d" % (p, t), files, {"tokens": ids, "positions": positions(cn), "router": {"visits": nv, "experts": 6, "top_k": 2}})
                rec["prompts"][p]["sha256"]["S_t%d" % t] = {e: sha(files[e]) for e in ("logits.f32", "layers.f32", "stepwise.f32", "teacher.layers.f32")}
                st.append("B %s t%d" % (p, t))
                for fl in ck.FAULTS:
                    bad = list(cly)
                    bad[(10 * n + 1) * 4] += 50.0  # a jump at visit 10, token 1, no set difference
                    nf = dict(files, **{"layers.f32": b32(bad)})
                    self.gput("N_%s_%s_t%d" % (fl, p, t), nf, {"tokens": ids, "positions": positions(cn), "loop": {"fault": fl},
                                                                "router": {"visits": nv, "experts": 6, "top_k": 2}})
                    rec2["n"].setdefault("%s_%s" % (fl, p), {"sha256": {}})["sha256"]["S_t%d" % t] = {
                        e: sha(nf[e]) for e in ("logits.f32", "layers.f32", "stepwise.f32", "teacher.layers.f32")}
                    st.append("N %s %s t%d" % (fl, p, t))
        with open(os.path.join(self.o, "r00.json"), "w") as f:
            json.dump(r00, f)
        self.r01 = os.path.join(d, "r01.json")
        self.r02 = os.path.join(d, "q02.json")
        with open(self.r01, "w") as f:
            json.dump(rec, f)
        with open(self.r02, "w") as f:
            json.dump(rec2, f)
        self.status = "".join("2026-12-06T00:00:00Z %s rc=0 peak 1 MiB: ok\n" % x for x in st)
        with open(os.path.join(self.q, "STATUS"), "w") as f:
            f.write(self.status)

    def tearDown(self):
        shutil.rmtree(self.d)

    def put(self, d, name, b):
        with open(os.path.join(d, name), "wb") as f:
            f.write(b)

    def jput(self, name, j):
        with open(os.path.join(self.q, name), "w") as f:
            json.dump(j, f)

    def gput(self, stem, files, j):
        for e, b in files.items():
            self.put(self.q, "%s.%s" % (stem, e), b)
        self.jput(stem + ".json", j)

    def check(self):
        return ck.check(self.q, self.o, self.q00, self.rd, self.r01, self.r02, "0", cfg=CFG)

    def test_legal(self):
        r = self.check()
        self.assertEqual(r["verdict"], "PASS", json.dumps(r, default=str)[:2000])
        n_run = r["prompts"]["p2"]["n"]["N_norm_p2_t3"]
        self.assertEqual(n_run["caught"], ["S5b c"])

    def test_fault_that_s5b_lets_through(self):
        with open(os.path.join(self.q, "B_p1_t2.layers.f32"), "rb") as f:
            b = f.read()
        self.put(self.q, "N_shared_p1_t2.layers.f32", b)
        with open(self.r02) as f:
            rec2 = json.load(f)
        rec2["n"]["shared_p1"]["sha256"]["S_t2"]["layers.f32"] = sha(b)
        with open(self.r02, "w") as f:
            json.dump(rec2, f)
        r = self.check()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertIn("N N_shared_p1_t2: S5b passes a faulty loop", r["prompts"]["p1"]["errors"])

    def test_fault_caught_only_as_a_flip(self):
        # a near-tie set difference at token 0, visit 0 puts the fault's jump in its cone: only d fires
        stem = os.path.join(self.q, "N_unfolded_p2_t2.router.f32")
        with open(stem, "rb") as f:
            g = array.array("f", f.read())
        a, b = self.near[("p2", 2)]
        g[a], g[b] = g[b] - 1e-4, g[a] + 1e-4
        self.put(self.q, "N_unfolded_p2_t2.router.f32", g.tobytes())
        r = self.check()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertEqual(r["prompts"]["p2"]["n"]["N_unfolded_p2_t2"]["caught"], ["S5b d"])
        self.assertIn("N N_unfolded_p2_t2: S5b finds no unexplained deviation (only S5b d)", r["prompts"]["p2"]["errors"])

    def test_flip_that_is_no_near_tie(self):
        free, teach, cpu, gr, tr, cr = base()
        o = ro(2, 3)
        row = cr[o:o + E]
        idx = sorted(range(E), key=lambda e: (-row[e], e))
        gr[o + idx[K]] = gr[o + idx[0]] + 1.0  # the GPU picks an expert 0.1 below the CPU's cut
        e, _ = run(free, teach, cpu, gr, tr, cr)
        self.assertTrue(any(x.startswith("S5b b") for x in e), e)

    def test_not_r01s_file(self):
        self.put(self.q, "B_p3_t3.stepwise.f32", b32([0.0] * (n * VOC)))
        r = self.check()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertTrue(any("B_p3_t3.stepwise.f32" in x for x in r["prompts"]["p3"]["errors"]))

    def test_missing_run_line(self):
        with open(os.path.join(self.q, "STATUS"), "w") as f:
            f.write(self.status.replace(" C p2 t3 rc=0", " C p2 t3 rc=1"))
        r = self.check()
        self.assertEqual((r["verdict"], r["runs"]["nonzero"]), ("FAIL", ["C p2 t3"]))


if __name__ == "__main__":
    unittest.main()
