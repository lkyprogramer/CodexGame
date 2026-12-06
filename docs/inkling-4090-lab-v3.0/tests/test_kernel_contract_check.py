import copy
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "q4"))
import kernel_contract_check as kc  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FUNCS = {"gemv": ["astral_gemv_bf16", "astral_gemv_nvfp4", "astral_gemv_bf16_rowblock", "astral_gemv_f32_rowblock"],
         "qwen": ["astral_qw_gdn_recur", "astral_qw_gdn_chunk"], "qwen4": ["astral_q4_idx_score", "astral_q4_idx_topk", "astral_q4_router"]}
LAUNCH = {"astral_gemv_bf16": (0, 0), "astral_gemv_nvfp4": (0, 0), "astral_qw_gdn_recur": (18560, 0), "astral_q4_idx_score": (0, 0),
          "astral_q4_idx_topk": (1168, 0), "astral_q4_router": (0, 0)}


def db(path, launches):
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE StringIds (id INTEGER PRIMARY KEY, value TEXT)")
    con.execute("CREATE TABLE CUPTI_ACTIVITY_KIND_KERNEL (start INT, end INT, shortName INT, demangledName INT, "
                "staticSharedMemory INT, dynamicSharedMemory INT, registersPerThread INT)")
    for i, (n, (st, dy)) in enumerate(launches.items()):
        con.execute("INSERT INTO StringIds VALUES (?, ?)", (i, n))
        for j in range(2):
            con.execute("INSERT INTO CUPTI_ACTIVITY_KIND_KERNEL VALUES (?, ?, ?, ?, ?, ?, ?)", (j * 100, j * 100 + 10, i, i, st, dy, 40))
    con.commit()
    con.close()


class Check(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.q, self.bin = t / "q", t / "astral"
        self.q.mkdir()
        self.bin.write_bytes(b"binary")
        self.contracts = json.loads((ROOT / "tools" / "q4" / "kernel_contracts.json").read_text())
        self.cpath = t / "contracts.json"
        self.man = {"verdict": "PASS", "binary_sha256": kc.sha(str(self.bin)),
                    "modules": {m: {"functions": {f: {"LOCAL": 0, "REG": 40, "SHARED": 0} for f in fs}} for m, fs in FUNCS.items()}}
        self.txn = {"ok": True, "prompt": list(range(6144)), "arms": {"txn": {"pass": True, "rows_differing": 0, "prefill_equal": True,
                    "rounds": [{"k": k} for k in range(1, 8)]}}}
        dump = {"capacity": 8192, "tmax": 128, "tokens": 6144, "layers": [3, 39], "nonfinite": 0}
        self.dumps = {"def": dict(dump, score_bytes=32 << 20), "one": dict(dump, score_bytes=1)}
        self.status = "".join("2026-12-06T00:00:00Z %s rc=0: ok\n" % l for l in kc.LABELS)

    def tearDown(self):
        self.tmp.cleanup()

    def run_check(self, contracts=None, man=None, launches=None, txn=None, dumps=None, status=None, rcs="0", files=None):
        self.cpath.write_text(json.dumps(contracts or self.contracts))
        (self.q / "manifest.json").write_text(json.dumps(man or self.man))
        for t in kc.TRACES:
            p = self.q / ("%s.sqlite" % t)
            if p.exists():
                p.unlink()
            db(str(p), launches or LAUNCH)
        (self.q / "t_l.json").write_text(json.dumps(txn or self.txn))
        for k, v in (dumps or self.dumps).items():
            (self.q / ("d_%s.json" % k)).write_text(json.dumps(v))
        for s in kc.DUMP:
            for k in ("def", "one"):
                (self.q / ("d_%s.%s" % (k, s))).write_bytes((files or {}).get((k, s), b"same"))
        (self.q / "STATUS").write_text(self.status if status is None else status)
        return kc.check(str(self.cpath), str(self.q), str(self.bin), rcs)

    def test_legal(self):
        r = self.run_check()
        self.assertEqual(r["verdict"], "PASS", r["errors"])
        self.assertEqual(sorted(r["contracts"]), ["KC-01", "KC-02", "KC-03"])
        self.assertEqual(r["report"]["KC-02"]["astral_qw_gdn_recur"]["launched"]["max_smem"], 18560)

    def test_breaks(self):
        def c_mut(f):
            c = copy.deepcopy(self.contracts)
            f(c)
            return c

        def m_mut(f):
            m = copy.deepcopy(self.man)
            f(m)
            return m

        cases = {
            "contract field missing": {"contracts": c_mut(lambda c: c["contracts"][0].pop("fallback"))},
            "contract class": {"contracts": c_mut(lambda c: c["contracts"][1].update({"class": "C9"}))},
            "unknown evidence": {"contracts": c_mut(lambda c: c["contracts"][2]["evidence"].append("vibes"))},
            "manifest FAIL": {"man": m_mut(lambda m: m.update(verdict="FAIL"))},
            "other binary": {"man": m_mut(lambda m: m.update(binary_sha256="0" * 64))},
            "symbol missing": {"man": m_mut(lambda m: m["modules"]["qwen4"]["functions"].pop("astral_q4_idx_topk"))},
            "local spill": {"man": m_mut(lambda m: m["modules"]["gemv"]["functions"]["astral_gemv_bf16"].update(LOCAL=8))},
            "rowblock launched": {"launches": dict(LAUNCH, astral_gemv_bf16_rowblock=(128, 0))},
            "chunk over the limit": {"launches": dict(LAUNCH, astral_qw_gdn_chunk=(0, 203264))},
            "gdn not launched": {"launches": {k: v for k, v in LAUNCH.items() if k != "astral_qw_gdn_recur"}},
            "foreign kernel": {"launches": dict(LAUNCH, foreign=(0, 0))},
            "txn fault arm": {"txn": dict(self.txn, arms=dict(self.txn["arms"], gdn={"pass": False}))},
            "txn differing": {"txn": dict(self.txn, ok=False)},
            "txn k coverage": {"txn": dict(self.txn, arms={"txn": dict(self.txn["arms"]["txn"], rounds=[{"k": 1}])})},
            "txn short prompt": {"txn": dict(self.txn, prompt=[1, 2, 3])},
            "same score cap": {"dumps": {"def": self.dumps["def"], "one": dict(self.dumps["one"], score_bytes=32 << 20)}},
            "dump layers": {"dumps": {k: dict(v, layers=[3]) for k, v in self.dumps.items()}},
            "dump non-finite": {"dumps": {"def": self.dumps["def"], "one": dict(self.dumps["one"], nonfinite=2)}},
            "kept differs": {"files": {("one", "L39.kept.u32"): b"diff"}},
            "empty dump": {"files": {("def", "L3.out.f32"): b"", ("one", "L3.out.f32"): b""}},
            "status": {"status": self.status.replace("D one rc=0", "D one rc=1")},
            "rcs": {"rcs": "1"},
        }
        for what, kw in cases.items():
            self.assertEqual(self.run_check(**kw)["verdict"], "FAIL", what)
        self.assertEqual(self.run_check()["verdict"], "PASS")


if __name__ == "__main__":
    unittest.main()
