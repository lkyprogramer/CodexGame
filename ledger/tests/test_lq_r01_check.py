"""lq_r01_check (tools/q4/lq_r01_check.py): the LQ-R01 receipts pass when legal, and each broken fact fails: T1 not
the trunk (files, json, fingerprint), an oracle or T1 file that is not R00's, a wrong receipt field, a visit off the
oracle, a top-1 flip, a launch-dependent step, no loop effect, a long dump that is illegal, not the trunk's, not
launch-invariant or off the CPU's fresh state, a missing run line; the queue tail deletes only after a PASS
(v3.0.206)."""
import array, hashlib, json, math, os, random, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "q4"))
import lq_r01_check as ck  # noqa: E402

CFG = {"width": 4, "hidden": 2, "c": 4, "k": 2, "l16": 16, "l8": 8, "min_clean": 1}
W, H, N, V = CFG["width"], CFG["hidden"], 3, 7
QUEUE = Path(__file__).resolve().parents[1] / "tools" / "q4" / "lq_r01_queue.sh"
LOOP = {"dir": "lq", "core": [12, 28], "mixer_layers": [15, 19, 23, 27], "s_hat_mode": "rms_match", "zero_lora_b": 202}


def floats(rng, n, s=2.0):
    return [rng.uniform(-s, s) for _ in range(n)]


def b32(v):
    return array.array("f", v).tobytes()


def sha(b):
    return hashlib.sha256(b).hexdigest()


def noisy(rng, v, e):
    return [x + rng.uniform(-e, e) for x in v]


def positions(ids, logits):
    lg = array.array("f", logits)  # what the f32 file holds
    pos = []
    for i in range(N):
        row = list(lg[i * V:(i + 1) * V])
        o = sorted(range(V), key=lambda k: -row[k])
        m = max(row)
        lse = m + math.log(sum(math.exp(x - m) for x in row))
        pos.append({"token": ids[i], "top": [[o[0], row[o[0]]], [o[1], row[o[1]]]], "logsumexp": lse,
                    "next_nll": (lse - row[ids[i + 1] % V]) if i + 1 < N else None})
    return pos


def memory(state):
    return {"ledger_match": True, "state_allocated": state,
            "used": [{"mark": "context", "used": 1}, {"mark": "weights", "used": 10}, {"mark": "session", "used": 10 + state}, {"mark": "end", "used": 11 + state}]}


def gpu_json(t, ids, logits, gen, secs):
    return {"dir": "m", "tokens": ids, "capacity": 8192, "profile": "P0", "plan_fingerprint": ck.TRUNK_FP if t <= 1 else "f%d" % t,
            "loop": None if t == 0 else dict(LOOP, passes=t), "visits": len(ck.order(t)), "load_seconds": secs, "trace_seconds": secs / 10,
            "positions": positions(ids, logits), "nonfinite": {"logits": 0, "layers": 0, "stepwise_logits": 0, "teacher_logits": 0, "teacher_layers": 0},
            "memory": memory(100 * max(t, 1)), "generate": {"ids": gen, "prefill_seconds": secs, "decode_seconds": secs}}


def kept(n, swap=None):
    out = []
    for j in range(n):
        nb = (j + 1) // CFG["c"]
        want = min(CFG["k"], nb)
        ids = list(range(nb - want, nb))
        if swap is not None and j == swap and nb > want:
            ids[0] = 0  # still legal, a different set
        out += [len(ids)] + ids
    return array.array("I", out).tobytes()


def write(d, name, b):
    Path(d, name).write_bytes(b if isinstance(b, bytes) else b.encode())


def dump(q, name, key, v, n, layer):
    rng = random.Random("%s/%d" % (key, v))
    vals = {"in.f32": b32(floats(rng, n * W)), "out.f32": b32(floats(rng, n * W)), "attn_in.f32": b32(floats(rng, n * H))}
    for e, b in vals.items():
        write(q, "L_%s.L%d.%s" % (name, v, e), b)
    if ck.q4_kept.is_qsa(layer):
        write(q, "L_%s.L%d.kept.u32" % (name, v), kept(n))


def make(root, seed=1, status=True):
    rng = random.Random(seed)
    q, o, q00, rd = (Path(root, x) for x in ("q", "o", "q00", "rd"))
    lines, r00 = [], {"verdict": "PASS", "prompts": {}}
    for pi, p in enumerate(ck.PROMPTS):
        ids = [10 * pi + k for k in range(N)]
        write(rd, p + ".ids", " ".join(map(str, ids)) + "\n")
        y1, lg1 = floats(rng, 40 * N * W), floats(rng, N * V)
        write(rd, p + ".logits.f32", b32(lg1))
        write(rd, p + ".layers.f32", b32(y1))
        write(q00, p + "_t1.json", json.dumps({"tokens": ids, "positions": positions(ids, lg1)}))
        shas = {"t1": {"logits": sha(b32(lg1)), "layers": sha(b32(y1))}}
        cpu = {1: (lg1, y1)}
        for t in (2, 3):
            lg = noisy(rng, lg1, 0.3)
            y = y1[:28 * N * W] + floats(rng, (len(ck.order(t)) - 28) * N * W)
            cpu[t] = (lg, y)
            write(o, "%s_t%d.logits.f32" % (p, t), b32(lg))
            write(o, "%s_t%d.layers.f32" % (p, t), b32(y))
            write(o, "%s_t%d.json" % (p, t), json.dumps({"tokens": ids, "positions": positions(ids, lg)}))
            shas["t%d" % t] = {"logits": sha(b32(lg)), "layers": sha(b32(y))}
        r00["prompts"][p] = {"errors": [], "sha256": shas}
        g1 = (b32(noisy(rng, lg1, 1e-6)), b32(noisy(rng, y1, 1e-6)), b32(noisy(rng, y1, 1e-6)))
        gen1 = [7] * 32
        for a, t in ck.S_ARMS.items():
            if t <= 1:
                lgb, lyb, tyb = g1
                gen = gen1
            else:
                lg, y = cpu[t]
                lgb, lyb, tyb = b32(noisy(rng, lg, 1e-6)), b32(noisy(rng, y, 1e-5)), b32(noisy(rng, y, 1e-6))
                gen = [t] * 32
            stem = "S_%s_%s" % (p, a)
            write(q, stem + ".logits.f32", lgb)
            write(q, stem + ".stepwise.f32", lgb)
            write(q, stem + ".layers.f32", lyb)
            write(q, stem + ".teacher.layers.f32", tyb)
            write(q, stem + ".json", json.dumps(gpu_json(t, ids, list(array.array("f", lgb)), gen, 30.0 + t)))
            lines.append("2026-12-06T00:00:00Z S %s %s rc=0 peak 1 MiB: ok" % (p, a))
    write(o, "r00.json", json.dumps(r00))
    for name, (t, pr, capk, tmax, vis) in ck.L_RUNS.items():
        n, ly = CFG[pr], ck.order(t)
        for v in vis:
            key = "trunk16" if (name in ("b16", "t1_16") or v == 3) else ("t3_16" if name.startswith("t3_16") else name)
            dump(q, name, key, v, n, ly[v])
        j = {"dir": "m", "tokens": n, "capacity": CFG[capk], "layers": vis, "load_seconds": 1.0, "weight_bytes": 1, "dump_seconds": 2.0,
             "score_bytes": 1, "tmax": tmax, "nonfinite": 0, "memory": memory(100 * max(t, 1)), "loop": None if t == 0 else dict(LOOP, passes=t),
             "plan_fingerprint": ck.TRUNK_FP if t <= 1 else "f%d" % t, "visits": len(ly)}
        write(q, "L_%s.json" % name, json.dumps(j))
        lines.append("2026-12-06T00:00:00Z L %s rc=0 peak 1 MiB: ok" % name)
    g = array.array("f", Path(q, "L_t3_16.L47.out.f32").read_bytes())
    write(q, "ref47.layer.f32", b32(noisy(rng, list(g), 1e-6)))
    write(q, "ref47.kept.u32", kept(CFG["l16"]))
    lines.append("2026-12-06T00:00:00Z ref47 rc=0: ok")
    if status:
        write(q, "STATUS", "\n".join(lines) + "\n")


class Check(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        for x in ("q", "o", "q00", "rd"):
            os.makedirs(os.path.join(self.root, x))
        make(self.root)
        self.q = os.path.join(self.root, "q")

    def tearDown(self):
        self.tmp.cleanup()

    def v(self, rcs="0"):
        r = self.root
        return ck.check(self.q, os.path.join(r, "o"), os.path.join(r, "q00"), os.path.join(r, "rd"), rcs, CFG)

    def path(self, d, name):
        return Path(self.root, d, name)

    def flip(self, d, name, at=-1):
        b = bytearray(self.path(d, name).read_bytes())
        b[at] ^= 1
        self.path(d, name).write_bytes(bytes(b))

    def edit_json(self, d, name, fn):
        p = self.path(d, name)
        j = json.loads(p.read_text())
        fn(j)
        p.write_text(json.dumps(j))

    def fails(self, where, prefix, msg=None):
        r = self.v()
        self.assertEqual(r["verdict"], "FAIL", msg)
        errs = r["long"]["errors"] if where == "long" else r["prompts"][where]["errors"]
        self.assertTrue(any(e.startswith(prefix) for e in errs), (msg, errs))
        return r

    def reset(self):
        self.tearDown()
        self.setUp()

    def test_visit_indices(self):
        self.assertEqual([ck.order(2)[v] for v in (28, 31, 55)], [12, 15, 39])
        self.assertEqual([ck.order(3)[v] for v in (44, 47, 71)], [12, 15, 39])
        self.assertEqual((len(ck.order(0)), len(ck.order(1)), len(ck.order(2)), len(ck.order(3))), (40, 40, 56, 72))

    def test_legal_passes(self):
        r = self.v()
        self.assertEqual(r["verdict"], "PASS", json.dumps(r)[:3000])
        a = r["prompts"]["p2"]["arms"]["t3"]
        self.assertLess(a["s5"]["logits_rel"], 1e-3)
        self.assertEqual(len(a["s2"]["teacher_delta_rel"]), 72)
        self.assertLess(r["long"]["l4"]["delta_rel"], 1e-3)
        self.assertGreater(r["long"]["l4"]["g6"]["selection_active_tokens"], 0)

    def test_t1_not_the_trunk(self):
        self.flip("q", "S_p2_t1.teacher.layers.f32")
        self.fails("p2", "S1")
        self.reset()
        self.edit_json("q", "S_p1_t1.json", lambda j: j["generate"].update(ids=[8] * 32))
        self.fails("p1", "S1")
        self.reset()
        self.edit_json("q", "S_p3_b.json", lambda j: j.update(plan_fingerprint="0" * 16))
        self.fails("p3", "S1")

    def test_oracle_and_t1_must_be_r00s(self):
        self.flip("o", "p1_t3.layers.f32")
        self.fails("p1", "S0")
        self.reset()
        self.flip("rd", "p2.logits.f32")
        self.fails("p2", "S0")
        self.reset()
        self.edit_json("o", "r00.json", lambda j: j.update(verdict="FAIL"))
        self.assertEqual(self.v()["verdict"], "FAIL")

    def test_receipt_fields(self):
        for k, val in (("passes", 2), ("s_hat_mode", "mul_ref_rms"), ("zero_lora_b", 201), ("core", [12, 27])):
            self.reset()
            self.edit_json("q", "S_p1_t3.json", lambda j: j["loop"].update({k: val}))
            self.fails("p1", "S0", k)
        for name, fn in (("S_p2_t3.json", lambda j: j.update(visits=56)), ("S_p2_b.json", lambda j: j["memory"].update(ledger_match=False)),
                         ("S_p2_b.json", lambda j: j["nonfinite"].update(layers=1)), ("S_p2_t1.json", lambda j: j.pop("generate")),
                         ("S_p2_b.json", lambda j: j.update(loop=dict(LOOP, passes=1)))):
            self.reset()
            self.edit_json("q", name, fn)
            self.fails("p2", "S0", name)
        self.reset()
        p = self.path("q", "S_p3_t2.layers.f32")
        p.write_bytes(p.read_bytes()[:-4])
        self.fails("p3", "S0")

    def test_visit_off_the_oracle(self):
        b = array.array("f", self.path("q", "S_p2_t2.teacher.layers.f32").read_bytes())
        per = N * W
        for i in range(30 * per, 31 * per):
            b[i] += 0.5
        self.path("q", "S_p2_t2.teacher.layers.f32").write_bytes(b.tobytes())
        r = self.fails("p2", "S2")
        self.assertEqual(r["prompts"]["p2"]["arms"]["t2"]["s2"]["worst_visit"], 30)

    def test_top1_flip_and_launches(self):
        def flip_top(j):
            pos = j["positions"][1]
            pos["top"] = [[(pos["top"][0][0] + 1) % V, pos["top"][0][1]], pos["top"][1]]
        self.edit_json("q", "S_p1_t2.json", flip_top)
        self.fails("p1", "S3")
        self.reset()
        self.flip("q", "S_p3_t3.stepwise.f32")
        self.fails("p3", "S4")

    def test_no_loop_effect(self):
        for e in ("logits.f32", "stepwise.f32"):
            self.path("q", "S_p2_t3." + e).write_bytes(self.path("q", "S_p2_t1." + e).read_bytes())
        self.fails("p2", "S5")

    def jump(self, token, teacher_too=False, logits_shift=0.3):
        """A free-run jump at visit 35 onwards on one token (and the logits there shifted, top-1 and NLLs kept)."""
        per = N * W
        names = ["S_p2_t2.layers.f32"] + (["S_p2_t2.teacher.layers.f32"] if teacher_too else [])
        for name in names:
            b = array.array("f", self.path("q", name).read_bytes())
            vs = range(35, 56) if name == "S_p2_t2.layers.f32" else (35,)
            for v in vs:
                for k in range(W):
                    b[v * per + token * W + k] += 0.5
            self.path("q", name).write_bytes(b.tobytes())
        for e in ("logits.f32", "stepwise.f32"):
            b = array.array("f", self.path("q", "S_p2_t2." + e).read_bytes())
            for k in range(V):
                b[token * V + k] += logits_shift
            self.path("q", "S_p2_t2." + e).write_bytes(b.tobytes())

    def test_routing_flip_is_left_out(self):
        self.jump(2)
        r = self.v()
        s5 = r["prompts"]["p2"]["arms"]["t2"]["s5"]
        self.assertEqual(r["verdict"], "PASS", r["prompts"]["p2"]["errors"])
        self.assertEqual((s5["flip"], s5["positions_used"], s5["first_jump"]["visit"], s5["first_jump"]["token"]), (True, 2, 35, 2))
        self.assertGreater(s5["all_positions"]["logits_rel"], ck.EFFECT)

    def test_jump_the_teacher_shares_fails(self):
        self.jump(2, teacher_too=True)
        r = self.fails("p2", "S5")
        self.assertFalse(r["prompts"]["p2"]["arms"]["t2"]["s5"]["flip"])

    def test_flip_too_early_fails(self):
        self.jump(0)
        r = self.fails("p2", "S5")
        self.assertEqual(r["prompts"]["p2"]["arms"]["t2"]["s5"]["positions_used"], 0)

    def test_long_receipts(self):
        self.path("q", "L_t3_16.L47.kept.u32").write_bytes(kept(CFG["l16"])[:-4])
        self.fails("long", "L0")
        self.reset()
        write(self.q, "L_t2_16.L28.kept.u32", kept(CFG["l16"]))
        self.fails("long", "L0")
        self.reset()
        os.remove(os.path.join(self.q, "L_t3_16_171.L44.attn_in.f32"))
        self.fails("long", "L0")
        for name, fn in (("L_t3_16_1.json", lambda j: j.update(tmax=128)), ("L_b16.json", lambda j: j.update(nonfinite=1)),
                         ("L_t1_8.json", lambda j: j["memory"].update(ledger_match=False)), ("L_b16.json", lambda j: j.update(loop=dict(LOOP, passes=3)))):
            self.reset()
            self.edit_json("q", name, fn)
            self.fails("long", "L0", name)

    def test_long_bypass_prelude_launches(self):
        self.flip("q", "L_t1_16.L39.out.f32")
        self.fails("long", "L1")
        self.reset()
        self.flip("q", "L_t3_16.L3.in.f32")
        self.fails("long", "L2")
        self.reset()
        write(self.q, "L_t3_16_1.L47.kept.u32", kept(CFG["l16"], swap=15))
        self.fails("long", "L3")

    def test_fresh_state(self):
        b = array.array("f", self.path("q", "ref47.layer.f32").read_bytes())
        for i in range(0, len(b), 3):
            b[i] += 1.0
        self.path("q", "ref47.layer.f32").write_bytes(b.tobytes())
        self.fails("long", "L4")
        self.reset()
        write(self.q, "ref47.kept.u32", kept(CFG["l16"], swap=14))  # legal, but 15 / 16 tokens the same < 97%
        self.fails("long", "L4")
        self.reset()
        os.remove(os.path.join(self.q, "ref47.layer.f32"))
        self.fails("long", "L4")

    def test_runs(self):
        self.assertEqual(self.v("1")["verdict"], "FAIL")
        st = Path(self.q, "STATUS")
        st.write_text(st.read_text().replace("L t3_8 rc=0", "L t3_8 rc=124"))
        self.assertEqual(self.v()["verdict"], "FAIL")
        self.reset()
        st = Path(self.q, "STATUS")
        st.write_text("".join(l + "\n" for l in st.read_text().splitlines() if "ref47" not in l))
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
        for x in ("q", "o", "q00", "rd", "runs/q4"):
            os.makedirs(os.path.join(self.lab, x))
        self.q = os.path.join(self.lab, "q")
        self.ck = os.path.join(self.lab, "ck.py")
        Path(self.ck).write_text("import sys\nsys.path.insert(0, %r)\nimport lq_r01_check as c\nc.CFG.update(%r)\nsys.exit(c.main())\n" % (os.path.dirname(ck.__file__), CFG))

    def tearDown(self):
        self.tmp.cleanup()

    def run_tail(self, rcs="0", status=True):
        make(self.lab, status=status)
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "Q": self.q, "O": os.path.join(self.lab, "o"), "B": os.path.join(self.lab, "q00"),
               "RD": os.path.join(self.lab, "rd"), "rcs": rcs, "PY": sys.executable, "CK": self.ck, "LAB": self.lab}
        subprocess.run(["bash", "-c", tail_script()], env=env, check=True, capture_output=True, timeout=300)
        here = sorted(x for x in os.listdir(self.q) if x.endswith((".f32", ".u32")))
        moved = [d for d in os.listdir(os.path.join(self.lab, "runs", "q4")) if d.startswith("lqgpu_")]
        return here, moved, Path(self.q, "STATUS").read_text()

    def test_pass_deletes_and_keeps_t2_t3(self):
        here, moved, status = self.run_tail()
        self.assertEqual(here, [])
        self.assertEqual(len(moved), 1)
        kept_ = sorted(os.listdir(os.path.join(self.lab, "runs", "q4", moved[0])))
        self.assertEqual([x for x in kept_ if x.endswith(".f32")],
                         sorted("S_%s_%s.%s" % (p, a, e) for p in ck.PROMPTS for a in ("t2", "t3") for e in ck.S_FILES))
        self.assertIn("r01.json", kept_)
        self.assertIn("RESULT LQ-R01 fixed-T GPU loop verdict PASS", status)

    def test_fail_keeps_everything(self):
        for kw in ({"rcs": "1"}, {"status": False}):
            self.tearDown()
            self.setUp()
            here, moved, status = self.run_tail(**kw)
            self.assertEqual(moved, [], kw)
            self.assertGreater(len(here), 60, kw)
            self.assertIn("verdict FAIL", status, kw)


if __name__ == "__main__":
    unittest.main()
