"""Tests for tools/q4/q4_13_check.py (Q4-13 strict check) and the tail of tools/q4/q4_13_queue.sh, on synthetic data."""
import importlib.util
import contextlib
import io
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("q4_13_check", os.path.join(HERE, "..", "tools", "q4", "q4_13_check.py"))
ck = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ck)
QUEUE = os.path.join(HERE, "..", "tools", "q4", "q4_13_queue.sh")
B = 4


def path_at(stream, a):
    """The synthetic draft at anchor a: the stream's next B - 1 tokens, token a % B replaced (a % B == B - 1: none)."""
    toks = stream[a + 1:a + B]
    c = a % B
    if c < B - 1:
        toks[c] = 1000 + toks[c]
    return toks


def common(p, q):
    n = 0
    for x, y in zip(p, q):
        if x != y:
            break
        n += 1
    return n


class Q413(unittest.TestCase):
    def setUp(self):
        self.saved = {k: getattr(ck, k) for k in ("N", "BLOCK", "TOPK", "PROMPTS", "CPU_PROMPTS", "SPARSE_FROM")}
        ck.N, ck.BLOCK, ck.TOPK = 70, B, 3
        ck.PROMPTS = {"a1": 5, "l": 9}
        ck.CPU_PROMPTS = ("a1",)
        ck.SPARSE_FROM = 6
        self.d = tempfile.mkdtemp()
        self.q, self.r8, self.q11 = (os.path.join(self.d, x) for x in ("q", "r8", "q11"))
        for x in (self.q, self.r8, self.q11):
            os.mkdir(x)
        self.build()

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(ck, k, v)
        shutil.rmtree(self.d)

    def put(self, name, obj, d=None):
        with open(os.path.join(d or self.q, name), "w") as f:
            f.write(json.dumps(obj) if not isinstance(obj, str) else obj)

    def build(self):
        st = []
        for p, n in ck.PROMPTS.items():
            prompt = [(7 * i + len(p)) % 500 for i in range(n)]
            plain = [(13 * i + 3) % 997 for i in range(ck.N)]
            stream = prompt + plain
            self.put(p + ".ids", " ".join(map(str, prompt)))
            if p in ck.CPU_PROMPTS:
                self.put(p + ".full.ids", " ".join(map(str, stream)), self.q11)
            else:
                self.put(p + ".full.ids", " ".join(map(str, stream)))
            rounds, pos, produced = [], n, 1
            while produced < ck.N:
                if pos <= len(stream) - B:
                    d = path_at(stream, pos)
                    j = common(d, stream[pos + 1:pos + B])
                else:  # past the stream's end: the target accepted drafts nobody can check (all of them here)
                    vis = stream[pos + 1:pos + B]
                    d = vis + [5000 + i for i in range(B - 1 - len(vis))]
                    j = B - 1
                bonus = stream[pos + j + 1] if pos + j + 1 < len(stream) else 7777
                rounds.append({"pos": pos, "anchor": stream[pos] if pos < len(stream) else 0, "drafts": d, "accepted": j,
                               "bonus": bonus, "draft_ms": 1.0, "verify_ms": 2.0, "commit_ms": 0.5})
                produced += j + 1
                pos += j + 1
            s = {"ids": prompt, "plain": {"tokens": plain, "decode_ms": 100.0, "steps": ck.N - 1},
                 "spec": {"tokens": list(plain), "produced": produced, "decode_ms": 80.0, "rounds": rounds},
                 "draft_ring": 3, "draft_bytes": 1, "memory": {"used": []}}
            self.put("S_%s.json" % p, s)
            anchors = []
            for a in range(n, len(stream) - B + 1):
                pth = path_at(stream, a)
                anchors.append({"anchor_pos": a, "anchor": stream[a], "path": pth, "cands": [[t, t + 2000, t + 3000] for t in pth],
                                "logits": [[3.0, 2.0, 1.0]] * (B - 1), "scores": [[5.0, 4.0, 3.0] for _ in pth]})
            self.put("W_%s.json" % p, {"ids": stream, "sweep": {"first": n, "anchors": anchors}})
            if p in ck.CPU_PROMPTS:
                self.write_ab(p, stream, {a["anchor_pos"]: a["path"] for a in anchors})
            st += ["2026-12-06T00:00:00Z S %s rc=0: x" % p, "2026-12-06T00:00:00Z W %s rc=0: x" % p]
        for p in ("p1", "p2", "p3"):
            st.append("2026-12-06T00:00:00Z R %s rc=0: x" % p)
            for e in ck.R_FILES:
                for d, name in ((self.q, "r_%s.%s" % (p, e)), (self.r8, "%s.%s" % (p, e))):
                    with open(os.path.join(d, name), "wb") as f:
                        f.write(bytes([len(p), len(e)]) * 64)
        self.put("STATUS", "\n".join(st) + "\n")

    def write_ab(self, p, stream, cpu):
        keys = sorted(cpu)
        mean = statistics.mean(common(cpu[a], stream[a + 1:a + B]) for a in keys)
        self.put("ab_%s.json" % p, {"anchors": keys, "tokens": stream, "arms": [
            {"arm": "next_attn_input", "paths": [cpu[a] for a in keys], "mean_accepted": mean},
            {"arm": "output_stream_mean", "paths": [[0] * (B - 1) for _ in keys], "mean_accepted": 0.0}]}, self.q11)

    def load(self, name, d=None):
        with open(os.path.join(d or self.q, name)) as f:
            return json.load(f)

    def run_check(self, rcs="0"):
        return ck.check(self.q, self.r8, self.q11, rcs)

    def cpu_flip(self, anchors, gap):
        """The CPU picks the GPU's second candidate at row 0 of these anchors; its GPU score trails by gap."""
        w = self.load("W_a1.json")
        stream = w["ids"]
        cpu = {a["anchor_pos"]: list(a["path"]) for a in w["sweep"]["anchors"]}
        for a in w["sweep"]["anchors"]:
            if a["anchor_pos"] in anchors:
                cpu[a["anchor_pos"]][0] = a["cands"][0][1]
                a["scores"][0][1] = a["scores"][0][0] - gap
        self.put("W_a1.json", w)
        self.write_ab("a1", stream, cpu)

    def test_consistent_queue_passes(self):
        r = self.run_check()
        self.assertEqual(r["verdict"], "PASS", json.dumps(r, indent=1)[:3000])
        self.assertGreater(r["coverage"]["full_accept"], 0)
        self.assertGreater(r["coverage"]["replay"], 0)
        self.assertEqual(r["prompts"]["a1"]["cpu"]["rate"], 1.0)

    def test_spec_token_differing_fails(self):
        s = self.load("S_a1.json")
        s["spec"]["tokens"][10] += 1
        self.put("S_a1.json", s)
        self.assertEqual(self.run_check()["verdict"], "FAIL")

    def test_plain_differing_from_q11_fails(self):
        with open(os.path.join(self.q11, "a1.full.ids")) as f:
            ids = f.read().split()
        ids[-1] = "999"
        self.put("a1.full.ids", " ".join(ids), self.q11)
        self.assertEqual(self.run_check()["verdict"], "FAIL")

    def test_wrong_accepted_or_bonus_fails(self):
        for key, delta in (("accepted", 1), ("bonus", 1)):
            self.build()
            s = self.load("S_l.json")
            r = next(x for x in s["spec"]["rounds"] if x["accepted"] < B - 2)
            r[key] += delta
            self.put("S_l.json", s)
            self.assertEqual(self.run_check()["verdict"], "FAIL", key)

    def test_accepting_less_than_the_stream_confirms_fails(self):
        s = self.load("S_l.json")
        r = next(x for x in s["spec"]["rounds"] if x["accepted"] == B - 1 and x["pos"] <= 9 + ck.N - B)
        r["accepted"] = B - 2
        r["bonus"] = s["ids"][r["pos"] + B - 1] if r["pos"] + B - 1 < 9 else (s["ids"] + s["plain"]["tokens"])[r["pos"] + B - 1]
        self.put("S_l.json", s)
        self.assertEqual(self.run_check()["verdict"], "FAIL")

    def test_round_accepting_past_the_stream_end(self):
        ck.N = 4
        stream = [10, 11, 12, 13, 14]  # prompt [10], plain [11..14]
        r0 = {"pos": 1, "anchor": 11, "drafts": [77, 0, 0], "accepted": 0, "bonus": 12}
        r1 = {"pos": 2, "anchor": 12, "drafts": [13, 14, 50], "accepted": 3, "bonus": 7777}  # 50 lies past the end
        errs, acc = ck.check_rounds({"rounds": [r0, r1], "produced": 6}, stream, 1)
        self.assertEqual((errs, acc), ([], [0, 3]))
        r1["accepted"] = 1  # the stream confirms 2
        self.assertTrue(ck.check_rounds({"rounds": [r0, r1], "produced": 4}, stream, 1)[0])

    def test_round_gap_fails(self):
        s = self.load("S_l.json")
        s["spec"]["rounds"][3]["pos"] += 1
        self.put("S_l.json", s)
        self.assertEqual(self.run_check()["verdict"], "FAIL")

    def test_round_draft_differing_from_sweep_fails(self):
        w = self.load("W_l.json")
        s = self.load("S_l.json")
        pos = s["spec"]["rounds"][2]["pos"]
        a = next(x for x in w["sweep"]["anchors"] if x["anchor_pos"] == pos)
        a["path"][-1] += 1
        self.put("W_l.json", w)
        r = self.run_check()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertEqual(r["prompts"]["l"]["rounds_vs_sweep"]["differing"], 1)

    def test_missing_sweep_anchor_fails(self):
        w = self.load("W_l.json")
        del w["sweep"]["anchors"][5]
        self.put("W_l.json", w)
        self.assertEqual(self.run_check()["verdict"], "FAIL")

    def test_near_tie_difference_passes(self):
        self.cpu_flip({20}, 0.01)
        r = self.run_check()
        self.assertEqual(r["verdict"], "PASS", r["prompts"]["a1"]["errors"])
        self.assertEqual(r["prompts"]["a1"]["cpu"]["equal"], r["prompts"]["a1"]["cpu"]["anchors"] - 1)

    def test_difference_with_a_wide_gap_fails(self):
        self.cpu_flip({20}, 0.5)
        self.assertEqual(self.run_check()["verdict"], "FAIL")

    def test_cpu_token_outside_the_candidates_fails(self):
        w = self.load("W_a1.json")
        cpu = {a["anchor_pos"]: list(a["path"]) for a in w["sweep"]["anchors"]}
        cpu[20][0] = 4242
        self.write_ab("a1", w["ids"], cpu)
        self.assertEqual(self.run_check()["verdict"], "FAIL")

    def test_too_many_differences_fail_even_as_ties(self):
        self.cpu_flip({20, 24}, 0.001)  # 2 of 67 anchors: 0.970 < 0.98
        r = self.run_check()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertLess(r["prompts"]["a1"]["cpu"]["rate"], ck.MATCH_MIN)

    def test_regression_sha_mismatch_fails(self):
        with open(os.path.join(self.q, "r_p2.layers.f32"), "ab") as f:
            f.write(b"x")
        self.assertEqual(self.run_check()["verdict"], "FAIL")

    def test_runs_must_all_report_rc0(self):
        self.assertEqual(self.run_check(rcs="1")["verdict"], "FAIL")
        with open(os.path.join(self.q, "STATUS")) as f:
            st = f.read()
        self.put("STATUS", st.replace("W l rc=0", "W l rc=1"))
        self.assertEqual(self.run_check()["verdict"], "FAIL")
        self.put("STATUS", st.replace("2026-12-06T00:00:00Z S a1 rc=0: x\n", ""))
        self.assertEqual(self.run_check()["verdict"], "FAIL")

    def test_no_full_accept_round_fails(self):
        for p in ck.PROMPTS:
            s = self.load("S_%s.json" % p)
            for r in s["spec"]["rounds"]:
                if r["accepted"] == B - 1:
                    r["accepted"] = 0  # rounds then no longer recompute either; coverage is reported 0
            self.put("S_%s.json" % p, s)
        r = self.run_check()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertEqual(r["coverage"]["full_accept"], 0)

    def test_l_round_inside_the_ring_fails(self):
        s = self.load("S_l.json")
        s["draft_ring"] = 100
        self.put("S_l.json", s)
        self.assertEqual(self.run_check()["verdict"], "FAIL")

    def test_receipt_is_written_before_the_verdict(self):
        out = os.path.join(self.d, "q13.json")
        argv = sys.argv
        try:
            sys.argv = ["q4_13_check.py", self.q, "--r8", self.r8, "--q11", self.q11, "--rcs", "0", "--out", out]
            with contextlib.redirect_stdout(io.StringIO()):
                rc = ck.main()
        finally:
            sys.argv = argv
        self.assertEqual(rc, 0)
        with open(out) as f:
            self.assertEqual(json.load(f)["verdict"], "PASS")


class QueueTail(unittest.TestCase):
    """The queue's tail, cut from q4_13_queue.sh and run in bash with a stub check: R's f32 go only on PASS + receipt."""

    def tail(self):
        with open(QUEUE) as f:
            lines = f.read().splitlines()
        a = next(i for i, x in enumerate(lines) if x.startswith('"$PY" -I "$CK"'))
        b = next(i for i in range(a, len(lines)) if lines[i] == "fi")
        return "\n".join(lines[a:b + 1])

    def run_tail(self, verdict, receipt=True):
        d = tempfile.mkdtemp()
        try:
            for p in ("p1", "p2"):
                open(os.path.join(d, "r_%s.logits.f32" % p), "wb").close()
            open(os.path.join(d, "S_a1.json"), "w").close()
            stub = os.path.join(d, "stub.py")
            with open(stub, "w") as f:
                f.write("import sys\nout = sys.argv[sys.argv.index('--out') + 1]\n")
                if receipt:
                    f.write("open(out, 'w').write('{}')\n")
                f.write("print(%r)\nsys.exit(0 if %r == 'PASS' else 1)\n" % (verdict, verdict))
            script = 'log() { echo "$*" >> "$Q/STATUS"; }\nQ=%s; PY=%s; CK=%s; R8=x; Q11=x; rcs=0\n%s\n' % (d, sys.executable, stub, self.tail())
            subprocess.run(["bash", "-c", script], check=True)
            return sorted(x for x in os.listdir(d) if x.endswith(".f32"))
        finally:
            shutil.rmtree(d)

    def test_pass_with_receipt_deletes(self):
        self.assertEqual(self.run_tail("PASS"), [])

    def test_fail_keeps(self):
        self.assertEqual(len(self.run_tail("FAIL")), 2)

    def test_pass_without_receipt_keeps(self):
        self.assertEqual(len(self.run_tail("PASS", receipt=False)), 2)


if __name__ == "__main__":
    unittest.main()
