"""q4_06a_check (tools/q4/q4_06a_check.py): the strict, prompt-by-prompt check of Q4-11 step 2 receipts (v3.0.198).

The inline verdict of queue 2026-12-06a (package f3b5009) pooled the arms over the prompts that had them, so a prompt
without the k + 2 control still passed while the other two had it. old_rule restates that verdict; the first test shows
the hole and that the strict check closes it. The other tests break one receipt fact each."""
import hashlib, json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "q4"))
import q4_06a_check as ck  # noqa: E402

P, G = 4, 12  # prompt and generated lengths: anchors 4 .. 8
ACC = {"next_attn_input": 6, "output_stream_mean": 3, "attn_input_at_k": 2, "attn_input_at_k_plus_2": 1}


def h(s):
    return hashlib.sha256(s.encode()).hexdigest()


def arm(name, toks, anchors, acc):
    tensor, shift = ck.ARMS[name]
    paths = []
    for a in anchors:
        want = toks[a + 1:a + ck.BLOCK]
        paths.append(want[:acc] + [0] * (ck.BLOCK - 1 - acc))
    hist = [0] * ck.BLOCK
    hist[acc] = len(anchors)
    return {"arm": name, "tensor": tensor, "config_layer_ids": list(ck.RAW), "visits": [k + shift for k in ck.RAW],
            "mean_accepted": float(acc), "hist": hist, "accepted": [acc] * len(anchors), "paths": paths, "seconds": 1.0}


def make(q, drop=None, acc=None):
    """A legal queue dir; drop = (prompt, arm) leaves that arm out of that prompt."""
    q = Path(q)
    acc = acc or {}
    s2 = {"rcs": "0", "r": {k: True for k in ck.R_KEYS}, "d": {}}
    status = ["2026-12-06T00:00:00Z R %s rc=0: ok" % p for p in ("p1", "p2", "p3")]
    for i, p in enumerate(ck.PROMPTS):
        prompt = [1000 * (i + 1) + j for j in range(P)]
        gen = [1000 * (i + 1) + 100 + j for j in range(G)]
        full = prompt + gen
        (q / (p + ".ids")).write_text(" ".join(map(str, prompt)) + "\n")
        (q / (p + ".full.ids")).write_text(" ".join(map(str, full)) + "\n")
        (q / ("g_%s.json" % p)).write_text(json.dumps({"generate": {"ids": gen}}))
        (q / ("d_%s.json" % p)).write_text(json.dumps({"tokens": len(full), "layers": ck.LAYERS, "nonfinite": 0}))
        anchors = list(range(P, len(full) - ck.BLOCK + 1))
        arms = [arm(n, full, anchors, acc.get((p, n), a)) for n, a in ACC.items() if (p, n) != drop]
        (q / ("ab_%s.json" % p)).write_text(json.dumps({"tokens": full, "first": P, "step": 1, "block": ck.BLOCK,
                                                       "anchors": anchors, "dump": "/x/d_" + p, "arms": arms}))
        files = {}
        for l in ck.LAYERS:
            files["L%d.in" % l] = files.get("L%d.out" % (l - 1)) or h("%s in %d" % (p, l))
            files["L%d.out" % l] = h("%s out %d" % (p, l))
            files["L%d.attn_in" % l] = h("%s attn %d" % (p, l))
        s2["d"][p] = {"sha256": files, "nonfinite": 0}
        status += ["2026-12-06T00:00:00Z %s %s rc=0: ok" % (x, p) for x in "GDA"]
    (q / "s2.json").write_text(json.dumps(s2))
    (q / "STATUS").write_text("\n".join(status) + "\n")


def old_rule(q):
    """The A part of the queue 2026-12-06a inline verdict (f3b5009), restated."""
    pooled, best = {}, {}
    for p in ck.PROMPTS:
        arms = {a["arm"]: a for a in ck.jload(os.path.join(q, "ab_%s.json" % p))["arms"]}
        best[p] = max(arms, key=lambda n: arms[n]["mean_accepted"])
        for n, a in arms.items():
            s = pooled.setdefault(n, [0, 0])
            s[0] += sum(a["accepted"]); s[1] += len(a["accepted"])
    pm = {n: s / k for n, (s, k) in pooled.items() if k}
    nx = pm.get("next_attn_input", 0.0)
    margin = nx - max([v for n, v in pm.items() if n != "next_attn_input"] or [0.0])
    return all(b == "next_attn_input" for b in best.values()) and nx >= 1.5 and margin >= 0.5 and len(pm) == 4


class Check(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.q = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def edit(self, name, fn):
        p = Path(self.q) / name
        d = json.loads(p.read_text())
        fn(d)
        p.write_text(json.dumps(d))

    def verdict(self):
        return ck.check(self.q)

    def test_legal_passes(self):
        make(self.q)
        r = self.verdict()
        self.assertEqual(r["verdict"], "PASS", r)
        self.assertEqual(r["pooled"]["next_attn_input"], 6.0)

    def test_missing_control_in_one_prompt(self):
        make(self.q, drop=("a1", "attn_input_at_k_plus_2"))
        self.assertTrue(old_rule(self.q))  # the hole: pooled over the two prompts that have the arm
        r = self.verdict()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertTrue(any("arms" in e for e in r["prompts"]["a1"]["errors"]))
        self.assertIn("pooled means need all four arms in all three prompts", r["notes"])

    def test_duplicate_arm_name(self):
        make(self.q)
        self.edit("ab_a2.json", lambda d: d["arms"][3].update(arm="attn_input_at_k"))
        self.assertEqual(self.verdict()["verdict"], "FAIL")

    def test_control_reads_the_tested_visits(self):
        make(self.q)
        self.edit("ab_a3.json", lambda d: d["arms"][3].update(visits=[20, 24, 28, 32, 36]))
        r = self.verdict()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertTrue(any("visits" in e for e in r["prompts"]["a3"]["errors"]))

    def test_recorded_counts_not_from_paths(self):
        make(self.q)
        def bump(d):
            a = d["arms"][1]
            a["accepted"] = [7] * len(a["accepted"])
            a["mean_accepted"] = 7.0
        self.edit("ab_a1.json", bump)
        r = self.verdict()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertTrue(any("differs from its paths" in e for e in r["prompts"]["a1"]["errors"]))
        self.assertEqual(r["prompts"]["a1"]["mean"]["output_stream_mean"], 3.0)  # pooled from the paths, not the record

    def test_tokens_differ_from_the_generated_ids(self):
        make(self.q)
        self.edit("ab_a2.json", lambda d: d["tokens"].__setitem__(-1, 7))
        self.assertEqual(self.verdict()["verdict"], "FAIL")

    def test_anchor_list_shifted(self):
        make(self.q)
        self.edit("ab_a2.json", lambda d: d.update(anchors=[a + 1 for a in d["anchors"]]))
        self.assertEqual(self.verdict()["verdict"], "FAIL")

    def test_tie_is_not_best(self):
        make(self.q, acc={("a3", "output_stream_mean"): 6})
        self.assertTrue(old_rule(self.q))  # max() keeps the first of equal arms
        r = self.verdict()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertTrue(any("strictly best" in e for e in r["prompts"]["a3"]["errors"]))

    def test_thresholds_unchanged(self):
        make(self.q, acc={(p, n): {"next_attn_input": 3, "output_stream_mean": 2}.get(n, 1) for p in ck.PROMPTS for n in ACC})
        r = self.verdict()
        self.assertEqual(r["verdict"], "PASS", r)  # margin exactly 1.0 >= 0.5, mean 3 >= 1.5
        make(self.q, acc={(p, n): {"next_attn_input": 1, "output_stream_mean": 0}.get(n, 0) for p in ck.PROMPTS for n in ACC})
        self.assertEqual(self.verdict()["verdict"], "FAIL")  # mean 1 < 1.5

    def test_missing_prompt_receipt(self):
        make(self.q)
        os.remove(os.path.join(self.q, "ab_a3.json"))
        self.assertEqual(self.verdict()["verdict"], "FAIL")

    def test_r_and_d_and_runs(self):
        for name, fn in (("s2.json", lambda d: d["r"].update({"p2.logits.f32": False})),
                         ("s2.json", lambda d: d["d"]["a1"]["sha256"].update({"L24.in": "0" * 64})),
                         ("s2.json", lambda d: d["d"]["a2"]["sha256"].pop("L37.attn_in")),
                         ("s2.json", lambda d: d.update(rcs="1"))):
            make(self.q)
            self.edit(name, fn)
            self.assertEqual(self.verdict()["verdict"], "FAIL", name)
        make(self.q)
        st = Path(self.q) / "STATUS"
        st.write_text(st.read_text().replace("D a2 rc=0", "D a2 rc=124"))
        self.assertEqual(self.verdict()["verdict"], "FAIL")
        make(self.q)
        st.write_text("".join(l + "\n" for l in st.read_text().splitlines() if " A a1 " not in l))
        self.assertEqual(self.verdict()["verdict"], "FAIL")

    def test_r_sha_pairs(self):
        make(self.q)
        def pairs(d):
            d["r_sha"] = {k: [h(k), h(k)] for k in ck.R_KEYS}
        self.edit("s2.json", pairs)
        self.assertEqual(self.verdict()["r"]["from"], "sha256 pairs")
        self.assertEqual(self.verdict()["verdict"], "PASS")
        self.edit("s2.json", lambda d: d["r_sha"].update({"p3.layers.f32": [h("a"), h("b")]}))
        self.assertEqual(self.verdict()["verdict"], "FAIL")


QUEUE = Path(__file__).resolve().parents[1] / "tools" / "q4" / "q4_06a_queue.sh"


def tail_script():
    """The end of q4_06a_queue.sh from the receipt step on, with log / guard / python stubbed."""
    src = QUEUE.read_text()
    i = src.index('"$PY" -I - "$Q" "$R8" "$rcs" "$LAYERS"')
    return 'set -u\nlog() { echo "$*" >> "$Q/STATUS"; }\ng() { :; }\n' + src[i:]


@unittest.skipUnless(shutil.which("bash"), "needs bash")
class QueueTail(unittest.TestCase):
    """The raw files go only after the strict check says PASS with its receipt on disk (v3.0.198)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.q = os.path.join(self.tmp.name, "q")
        self.r8 = os.path.join(self.tmp.name, "r8")
        os.makedirs(self.q)
        os.makedirs(self.r8)

    def tearDown(self):
        self.tmp.cleanup()

    def run_tail(self, drop=None, rcs="0", break_ab=False):
        make(self.q, drop=drop)
        s2 = json.loads((Path(self.q) / "s2.json").read_text())
        os.remove(os.path.join(self.q, "s2.json"))
        for p in ck.PROMPTS:
            for k, v in s2["d"][p]["sha256"].items():
                Path(self.q, "d_%s.%s.f32" % (p, k)).write_text(v)
        for k in ck.R_KEYS:
            Path(self.q, "r_" + k).write_text(k)
            Path(self.r8, k).write_text(k)
        for p in ("p1", "p2", "p3"):
            rj = json.dumps(dict({f: [p, f] for f in ck.R_FIELDS}, generate={"ids": [1, 2, 3]}))
            Path(self.q, "r_%s.json" % p).write_text(rj)
            Path(self.r8, "%s.json" % p).write_text(rj)
        if break_ab:
            Path(self.q, "ab_a2.json").write_text("{")
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "Q": self.q, "R8": self.r8, "rcs": rcs,
               "LAYERS": ",".join(map(str, ck.LAYERS)), "PY": sys.executable, "CK": str(Path(ck.__file__))}
        subprocess.run(["bash", "-c", tail_script()], env=env, check=True, capture_output=True, timeout=120)
        f32 = [x for x in os.listdir(self.q) if x.endswith(".f32")]
        status = Path(self.q, "STATUS").read_text()
        return f32, status

    def test_pass_deletes_after_the_receipts(self):
        f32, status = self.run_tail()
        self.assertEqual(f32, [])
        self.assertIn("RESULT Q4-11 step 2 verdict PASS", status)
        self.assertTrue(json.loads(Path(self.q, "s2_check.json").read_text())["r"]["from"] == "sha256 pairs")

    def test_fail_keeps_the_raw_files(self):
        for kw in ({"drop": ("a1", "attn_input_at_k_plus_2")}, {"rcs": "1"}, {"break_ab": True}):
            self.tearDown(); self.setUp()
            f32, status = self.run_tail(**kw)
            self.assertEqual(len(f32), 3 * 45 + len(ck.R_KEYS), kw)
            self.assertIn("RESULT Q4-11 step 2 verdict FAIL", status, kw)
            self.assertIn("f32 files kept", status, kw)


if __name__ == "__main__":
    unittest.main()
