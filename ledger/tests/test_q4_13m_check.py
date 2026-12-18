"""q4_13m_check (tools/q4/q4_13m_check.py): legal receipts pass; each broken fact fails: GPU logits off the CPU's,
a draft not the GPU argmax, a ledger without mtp_state, a fresh check not bit for bit, rounds that do not rebuild the
tokens, S rounds off C's, DFlash2 rounds off Q4-13's, two commit modes, a missing run line; the default rules follow the
timings and the tokens per round (Q4-13M)."""
import array, json, os, random, shutil, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "q4"))
import q4_13m_check as ck  # noqa: E402
import lq_pw04_check as pw4  # noqa: E402

ck.STREAMS, ck.HIDDEN, ck.VOCAB = 2, 4, 12
N = pw4.N
LEDGER = {"ledger_match": True, "ledger": [{"name": "mtp_state", "planned": 500, "allocated": 500}]}


def put(path, code, vals):
    Path(path).write_bytes(array.array(code, vals).tobytes())


def make_rounds(full, n_ids, d, acc_of):
    rs, seq, pos, i = [], [full[0]], n_ids, 0
    while len(seq) < N:
        idx = len(seq) - 1
        acc = min(acc_of(i), d)
        drafts = full[idx + 1: idx + 1 + acc] + [900000 + j for j in range(d - acc)]
        bonus = full[idx + 1 + acc]
        rs.append({"pos": pos, "anchor": full[idx], "drafts": drafts, "accepted": acc, "bonus": bonus, "draft_ms": 1.0, "verify_ms": 2.0, "commit_ms": 0.5})
        seq += drafts[:acc] + [bonus]
        pos += acc + 1
        i += 1
    return rs, len(seq)


def mtp_run(full, n_ids, h, d, ms, checks):
    rs, produced = make_rounds(full, n_ids, d, lambda i: (i * 7 + d + (1 if h == "stream" else 0)) % (d + 1))
    fc = [{"round": i, "pos": rs[i]["pos"], "anchor": rs[i]["anchor"], "fresh_anchor": rs[i]["anchor"], "drafts": rs[i]["drafts"],
           "fresh_drafts": rs[i]["drafts"], "equal": True, "logits_bitwise": True, "max_abs_diff": 0.0} for i in checks if i < len(rs)]
    return {"hnorm": h, "depth": d, "tokens": full[:N], "produced": produced, "equal_to_plain": True, "prefill_ms": 5.0,
            "decode_ms": ms * (N - 1), "rounds": rs, "fresh_check": fc}


class Check(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.q, self.q13 = os.path.join(self.d, "q"), os.path.join(self.d, "q13")
        os.makedirs(self.q)
        os.makedirs(self.q13)
        rng = random.Random(7)
        v = ck.VOCAB
        lines = []
        for p in ck.PROMPTS_A:
            ids = [rng.randrange(1, 100) for _ in range(3)]
            Path(self.q, p + ".ids").write_text(" ".join(map(str, ids)))
            for h in ck.HNORMS:
                base = os.path.join(self.q, "A_%s_%s" % (p, h))
                g = [rng.uniform(-5, 5) for _ in range(ck.DEPTH_A * v)]
                drafts = [max(range(v), key=lambda i: g[s * v + i]) for s in range(ck.DEPTH_A)]
                for s in range(ck.DEPTH_A):
                    g[s * v + drafts[s]] += 3.0
                put(base + ".mtp.f32", "f", g)
                g = list(array.array("f", g))
                put(base + ".h.f32", "f", [rng.uniform(-1, 1) for _ in range(len(ids) * ck.STREAMS * ck.HIDDEN)])
                anchor = 5
                Path(base + ".json").write_text(json.dumps({"ids": ids, "anchor": anchor, "drafts": drafts, "depth": ck.DEPTH_A, "hnorm": h, "experts": "nvfp4",
                                                            "streams": ck.STREAMS, "hidden": ck.HIDDEN, "vocab": v, "nonfinite": 0, "memory": LEDGER}))
                for e, noise in (("nvfp4", 1e-3), ("bf16", 0.2)):
                    c = [x + rng.uniform(-noise, noise) for x in g]
                    put(base + ".ref_%s.f64" % e, "d", c)
                    steps = []
                    for s in range(ck.DEPTH_A):
                        gs, cs = g[s * v:(s + 1) * v], c[s * v:(s + 1) * v]
                        rel = max(abs(a - b) for a, b in zip(gs, cs)) / max(1.0, max(abs(x) for x in cs))
                        steps.append({"step": s + 1, "input_token": anchor if s == 0 else drafts[s - 1], "gpu_draft": drafts[s], "relative": rel})
                    Path(base + ".ref_%s.json" % e).write_text(json.dumps({"experts": e, "hnorm": h, "tokens": len(ids), "steps": steps}))
                lines.append("A %s %s rc=0 peak 100 MiB" % (p, h))
                lines += ["X %s %s %s rc=0: done" % (p, h, e) for e in ("nvfp4", "bf16")]
        self.full = {}
        for p in ck.PROMPTS:
            full = [rng.randrange(1000) for _ in range(N + 12)]
            self.full[p] = full
            ids = [1, 2, 3, 4]
            df2_rounds, _ = make_rounds(full, len(ids), 7, lambda i: i % 8)
            Path(self.q13, "S_%s.json" % p).write_text(json.dumps({"plain": {"tokens": full[:N]}, "spec": {"tokens": full[:N], "rounds": df2_rounds}}))
            plain = {"tokens": full[:N], "steps": N - 1, "decode_ms": 10.0 * (N - 1)}
            runs = [mtp_run(full, len(ids), h, d, 5.0, ck.CHECKS) for h in ck.HNORMS for d in ck.DEPTHS]
            Path(self.q, "C_%s.json" % p).write_text(json.dumps({"ids": ids, "plain": plain, "gemv_shared": ck.SHARED, "commit_mode": "StateOnly", "memory": LEDGER,
                                                                   "mtp": {"depths": list(ck.DEPTHS), "hnorms": list(ck.HNORMS), "rotate": 0, "fresh_check": list(ck.CHECKS)},
                                                                   "spec_runs": runs}))
            lines.append("C %s rc=0 peak 100 MiB" % p)
            for k in range(1, ck.ROUNDS + 1):
                order = [("global", d) for d in ck.DEPTHS]
                order = order[k % 5:] + order[:k % 5]
                sruns = [mtp_run(full, len(ids), h, d, 6.0 - 0.5 * (d == 3), []) for h, d in order]
                Path(self.q, "S_%s_mtp_r%d.json" % (p, k)).write_text(json.dumps({"ids": ids, "plain": plain, "gemv_shared": ck.SHARED, "commit_mode": "StateOnly", "memory": LEDGER,
                                                                                    "mtp": {"depths": list(ck.DEPTHS), "hnorms": ["global"], "rotate": k, "fresh_check": []},
                                                                                    "spec_runs": sruns}))
                Path(self.q, "S_%s_df2_r%d.json" % (p, k)).write_text(json.dumps({"plain": plain, "gemv_shared": ck.SHARED, "commit_mode": "StateOnly", "memory": {"ledger_match": True},
                                                                                    "spec": {"tokens": full[:N], "rounds": df2_rounds, "decode_ms": 6.0 * (N - 1)}}))
                lines += ["S %s %s r%d rc=0 peak 100 MiB" % (p, a, k) for a in ("mtp", "df2")]
        Path(self.q, "STATUS").write_text("".join("2026-12-06T00:00:00Z %s\n" % x for x in lines))

    def tearDown(self):
        shutil.rmtree(self.d)

    def res(self, rcs="0"):
        return ck.check(self.q, self.q13, rcs)

    def edit(self, name, fn):
        p = Path(self.q, name)
        j = json.loads(p.read_text())
        fn(j)
        p.write_text(json.dumps(j))

    def test_legal_receipts_pass_and_decide(self):
        r = self.res()
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["verdict"], "PASS")
        dec = r["decision"]
        self.assertEqual(dec["best_depth"], 3)
        self.assertAlmostEqual(dec["geomean_mtp_over_df2"][3], 5.5 / 6.0)
        self.assertTrue(dec["adopt_mtp_default"])
        self.assertIn(dec["hnorm_default"], ("global", "stream"))
        self.assertEqual(r["runs"]["lines"], len(ck.run_names()))

    def test_no_adoption_when_one_prompt_is_slower(self):
        def slow(j):
            for x in j["spec_runs"]:
                x["decode_ms"] = 6.5 * (N - 1)
        for k in range(1, ck.ROUNDS + 1):
            self.edit("S_l_mtp_r%d.json" % k, slow)
        r = self.res()
        self.assertEqual(r["verdict"], "PASS")
        self.assertFalse(r["decision"]["adopt_mtp_default"])

    def test_gpu_logits_off_fail(self):
        base = os.path.join(self.q, "A_p2_stream")
        c = list(ck.floats(base + ".ref_nvfp4.f64", "d"))
        c[3] += 1.0
        put(base + ".ref_nvfp4.f64", "d", c)
        r = self.res()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertTrue(any("A_p2_stream step 1" in e for e in r["errors"]), r["errors"])

    def test_draft_not_argmax_fails(self):
        self.edit("A_p1_global.json", lambda j: j["drafts"].__setitem__(2, (j["drafts"][2] + 1) % ck.VOCAB))
        self.assertTrue(any("not the GPU logits' argmax" in e for e in self.res()["errors"]))

    def test_ledger_without_mtp_state_fails(self):
        self.edit("A_p3_global.json", lambda j: j.__setitem__("memory", {"ledger_match": True, "ledger": []}))
        self.assertTrue(any("mtp_state" in e for e in self.res()["errors"]))

    def test_fresh_check_not_bitwise_fails(self):
        self.edit("C_a2.json", lambda j: j["spec_runs"][3]["fresh_check"][1].__setitem__("logits_bitwise", False))
        self.assertTrue(any("fresh session's draft differs" in e for e in self.res()["errors"]))

    def test_missing_fresh_check_fails(self):
        self.edit("C_a1.json", lambda j: j["spec_runs"][0]["fresh_check"].pop())
        self.assertTrue(any("fresh checks at" in e for e in self.res()["errors"]))

    def test_rounds_not_rebuilding_fail(self):
        self.edit("C_a3.json", lambda j: j["spec_runs"][6]["rounds"][4].__setitem__("bonus", 777777))
        self.assertTrue(any("do not rebuild" in e for e in self.res()["errors"]))

    def test_s_rounds_off_c_fail(self):
        self.edit("S_a1_mtp_r2.json", lambda j: j["spec_runs"][0]["rounds"][1].__setitem__("accepted", 0))
        self.assertTrue(any("differ from C's" in e for e in self.res()["errors"]))

    def test_df2_rounds_off_q413_fail(self):
        self.edit("S_l_df2_r3.json", lambda j: j["spec"]["rounds"].pop())
        self.assertTrue(any("differ from Q4-13's" in e for e in self.res()["errors"]))

    def test_two_commit_modes_fail(self):
        self.edit("S_a2_df2_r1.json", lambda j: j.__setitem__("commit_mode", "Replay"))
        self.assertTrue(any("commit modes" in e for e in self.res()["errors"]))

    def test_replay_default_fails(self):
        self.edit("C_l.json", lambda j: j.__setitem__("commit_mode", "Replay"))
        for p in ck.PROMPTS:
            for k in range(1, ck.ROUNDS + 1):
                for a in ("mtp", "df2"):
                    self.edit("S_%s_%s_r%d.json" % (p, a, k), lambda j: j.__setitem__("commit_mode", "Replay"))
        r = self.res()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertTrue(any("C_l: commit mode 'Replay'" in e for e in r["errors"]), r["errors"])
        self.assertTrue(any("StateOnly, the default" in e for e in r["errors"]), r["errors"])

    def test_missing_run_line_and_rcs_fail(self):
        st = Path(self.q, "STATUS")
        st.write_text("".join(l + "\n" for l in st.read_text().splitlines() if "X p2 stream bf16" not in l))
        r = self.res(rcs="1")
        self.assertTrue(any("X p2 stream bf16" in e for e in r["errors"]))
        self.assertTrue(any("queue rcs" in e for e in r["errors"]))


if __name__ == "__main__":
    unittest.main()
