import copy
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

T = pathlib.Path(__file__).resolve().parent.parent / "tools" / "t58"
sys.path.insert(0, str(T))
import t58_sum as S  # noqa: E402

C = json.load(open(T / "t58_contract.json"))
SEQS = ["sn_0", "sn_1", "ln_0", "ln_1"]
GEN = 9


def contract():
    c = copy.deepcopy(C)
    c["validity"]["ctl_off_seqs"] = 1
    c["validity"]["ctl_fresh_seqs"] = 1
    c["early_exit"]["tau_quantiles"] = 8
    c["early_exit"]["sigma_quantiles"] = 3
    return c


def step(seq, pos, final=7, m1=5.0, ok1=True, m2=6.0, ok2=True, good_w=0.2, rel=0.1):
    exits = [{"pass": 1, "omega": 0.0, "pick": final if ok1 else 3, "margin": m1, "kl": 0.02},
             {"pass": 2, "omega": 0.0, "pick": final if ok2 else 3, "margin": m2, "kl": 0.01}]
    for w in (0.1, 0.2, 0.3, 0.5):
        good = abs(w - good_w) < 1e-9
        exits.append({"pass": 2, "omega": w, "pick": final if good else 3, "margin": 1.0, "kl": 0.001 if good else 0.2})
    part = {"cos21_32": 0.6, "omega_star": 0.3, "n21": 1.0, "n32": 1.0, "n2": 10.0, "rel21": rel, "cos12": 0.9}
    ls = {"final_pick": final, "final_margin": 3.0, "exits": exits, "l0": {"all": part, "a": part, "cur": part}}
    return {"seq": seq, "pos": pos, "final": final, "picks": [exits[0]["pick"], exits[1]["pick"]], "next": 1, "generated": True, "ls": ls}


def write_run(o, mutate=None):
    with open(os.path.join(o, "manifest.txt"), "w") as f:
        for s in SEQS:
            f.write("%s 10 %d /x/%s.ids\n" % (s, GEN, s))
    with open(os.path.join(o, "STATUS"), "w") as f:
        f.write("2026-12-04T00:00:00Z guard-start rc=0\n2026-12-04T00:01:00Z ls-a4 rc=0\n")
    runs = {}
    for m in ("a4", "a1"):
        lines = []
        for s in SEQS:
            for i in range(GEN + 1):
                # pass-1 exit wrong (and low margin) on every fifth step; pass 2 always right
                lines.append(step(s, 10 + i, m1=0.5 if i % 5 == 0 else 5.0, ok1=i % 5 != 0))
        runs[m] = lines
    if mutate:
        mutate(runs)
    for m, lines in runs.items():
        with open(os.path.join(o, m + ".jsonl"), "w") as f:
            f.write("".join(json.dumps(r) + "\n" for r in lines))
    off = [{"seq": r["seq"], "pos": r["pos"], "final": r["final"], "picks": [], "ls": None} for r in runs["a4"] if r["seq"] == "sn_0"]
    with open(os.path.join(o, "a4.off.jsonl"), "w") as f:
        f.write("".join(json.dumps(r) + "\n" for r in off))
    fresh = [dict(r, seq="") for r in runs["a4"] if r["seq"] == "ln_0"]
    with open(os.path.join(o, "a4.fresh.ln_0.jsonl"), "w") as f:
        f.write("".join(json.dumps(r) + "\n" for r in fresh))
    return runs


class T58Sum(unittest.TestCase):
    def run_sum(self, mutate=None, after=None):
        with tempfile.TemporaryDirectory() as o:
            write_run(o, mutate)
            if after:
                after(o)
            return S.report(o, contract())

    def test_valid_run_verdicts(self):
        lines, v = self.run_sum()
        self.assertEqual(v["T58"], "PASS (measurement valid)", lines)
        self.assertEqual(v["LOOPCD"], "GO")
        self.assertEqual(v["EARLY_EXIT"], "GO")
        self.assertEqual(v["L0_PREFILTER"], "PASS")

    def test_loopcd_fails_when_no_w_reaches_the_gate(self):
        def bad_w(runs):
            for r in runs["a4"]:
                for e in r["ls"]["exits"]:
                    if e["omega"] > 0:
                        e["pick"], e["kl"] = 3, 0.2
        _, v = self.run_sum(bad_w)
        self.assertEqual(v["LOOPCD"], "FAIL")

    def test_early_exit_holds_when_margins_carry_no_signal(self):
        def flat(runs):
            for k, r in enumerate(runs["a4"]):
                wrong = k % 4 == 0
                r["ls"]["exits"][0]["margin"] = 5.0
                r["ls"]["exits"][0]["pick"] = 3 if wrong else r["final"]
                r["picks"][0] = r["ls"]["exits"][0]["pick"]
                r["ls"]["exits"][1]["margin"] = 5.0
                r["ls"]["exits"][1]["pick"] = 3 if wrong else r["final"]
                r["picks"][1] = r["ls"]["exits"][1]["pick"]
        _, v = self.run_sum(flat)
        self.assertEqual(v["EARLY_EXIT"], "HOLD")

    def test_missing_step_is_invalid(self):
        _, v = self.run_sum(lambda runs: runs["a1"].pop())
        self.assertEqual(v["T58"], "INVALID")

    def test_missing_exit_is_invalid(self):
        _, v = self.run_sum(lambda runs: runs["a4"][3]["ls"]["exits"].pop())
        self.assertEqual(v["T58"], "INVALID")

    def test_host_gpu_pick_mismatch_is_invalid(self):
        def mm(runs):
            runs["a4"][0]["ls"]["final_pick"] = 99
        _, v = self.run_sum(mm)
        self.assertEqual(v["T58"], "INVALID")

    def test_off_control_difference_is_invalid(self):
        def after(o):
            p = os.path.join(o, "a4.off.jsonl")
            r = [json.loads(l) for l in open(p)]
            r[2]["final"] = 1234
            open(p, "w").write("".join(json.dumps(x) + "\n" for x in r))
        _, v = self.run_sum(after=after)
        self.assertEqual(v["T58"], "INVALID")

    def test_fresh_control_difference_is_invalid(self):
        def after(o):
            p = os.path.join(o, "a4.fresh.ln_0.jsonl")
            r = [json.loads(l) for l in open(p)]
            r[1]["ls"]["exits"][2]["kl"] = 0.5
            open(p, "w").write("".join(json.dumps(x) + "\n" for x in r))
        _, v = self.run_sum(after=after)
        self.assertEqual(v["T58"], "INVALID")

    def test_nonzero_rc_is_invalid(self):
        def after(o):
            open(os.path.join(o, "STATUS"), "a").write("2026-12-04T00:02:00Z ls-a1 rc=1\n")
        _, v = self.run_sum(after=after)
        self.assertEqual(v["T58"], "INVALID")

    def test_split(self):
        self.assertEqual(S.split_of("sn_4"), "cal")
        self.assertEqual(S.split_of("lc_7"), "hold")


class T58Prompts(unittest.TestCase):
    def test_manifest(self):
        with tempfile.TemporaryDirectory() as o:
            ids = [{"set": s, "case": k, "ids": list(range(5 + k))} for s in ("ln", "sn", "sc", "lc") for k in range(4)]
            src = os.path.join(o, "ids.json")
            json.dump(ids, open(src, "w"))
            subprocess.run([sys.executable, "-I", str(T / "t58_prompts.py"), src, o], check=True, capture_output=True)
            man = [l.split() for l in open(os.path.join(o, "manifest.txt"))]
            self.assertEqual(len(man), 16)
            self.assertEqual(man[0][:3], ["sn_0", "4", "256"])
            self.assertEqual([m[0] for m in man if m[0].startswith("ln")][0], "ln_0")
            self.assertEqual({m[2] for m in man if m[0][:2] in ("ln", "lc")}, {"128"})
            ctl = [l.split()[0] for l in open(os.path.join(o, "ctl.txt"))]
            self.assertEqual(ctl, ["sn_0", "sn_1", "sn_2", "sc_0", "sc_1", "sc_2"])
            fresh = [l.split()[0] for l in open(os.path.join(o, "fresh.txt"))]
            self.assertEqual(fresh, ["sn_0", "ln_0"])
            self.assertEqual(open(os.path.join(o, "p_sn_2.ids")).read().split(), [str(i) for i in range(7)])


if __name__ == "__main__":
    unittest.main()
