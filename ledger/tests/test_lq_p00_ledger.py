"""lq_p00_ledger (tools/q4/lq_p00_ledger.py): phases split at the idle gaps and booked by class; a split that does not
match the phases fails (v3.0.212)."""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "q4"))
import lq_p00_ledger as lg  # noqa: E402

GPU_HEAD = "Start (ns),Duration (ns),CorrId,GrdX,GrdY,GrdZ,BlkX,BlkY,BlkZ,Reg/Trd,StcSMem (MB),DymSMem (MB),Bytes (MB),Throughput (MB/s),SrcMemKd,DstMemKd,Device,Ctx,Strm,Name"
API_HEAD = "Start (ns),Duration (ns),Name,Result,CorrID,Pid,Tid,T-Pri,Thread Name"
MS = 1000000


def gpu_row(s, d, name, gx=1):
    return "%d,%d,1,%d,1,1,256,1,1,32,0,0,,,,,dev,1,7,%s" % (s, d, gx, name)


def api_row(s, d, name):
    return "%d,%d,%s,0,1,1,1,0,main" % (s, d, name)


class Ledger(unittest.TestCase):
    def build(self, extra_gap=True):
        g, h = ["NOTE: some text", GPU_HEAD], [API_HEAD]
        # load: an upload and a kernel at t = 0
        g += [gpu_row(0, 2 * MS, "[CUDA memcpy HtoD]"), gpu_row(3 * MS, MS, "astral_q4_add")]
        h += [api_row(0, 5 * MS, "cuMemcpyHtoD_v2")]
        t = 400 * MS
        for k in range(3):  # prefill: three launches of gemv / lm head / hc
            g += [gpu_row(t, 2 * MS, "astral_gemv_bf16", 4), gpu_row(t + 2 * MS, MS, "astral_gemv_bf16", 31040), gpu_row(t + 3 * MS, MS, "astral_q4_hc_mix")]
            h += [api_row(t - MS // 2, MS // 4, "cuLaunchKernel")]
            t += 5 * MS
        t += 400 * MS if extra_gap else 0
        for k in range(2):  # decode: two steps, a DtoH copy each
            g += [gpu_row(t, MS, "astral_gemv_nvfp4_s1"), gpu_row(t + MS, MS // 2, "[CUDA memcpy DtoH]")]
            h += [api_row(t - MS // 2, MS // 4, "cuLaunchKernel"), api_row(t + MS, MS, "cuStreamSynchronize")]
            t += 3 * MS
        h += [api_row(t + 2 * MS, 50 * MS, "cuMemFree_v2")]  # teardown after the last phase: not booked
        run = {"gap_ms": 300, "phases": [{"name": "prefill", "rows": 128, "launches": 3, "tokens": 300, "wall_ms": 16.0},
                                         {"name": "decode", "rows": 1, "launches": 2, "tokens": 2, "wall_ms": 6.0}]}
        return run, list(__import__("csv").DictReader(g[1:])), list(__import__("csv").DictReader(h))

    def test_split_and_classes(self):
        run, gr, ar = self.build()
        r = lg.ledger(run, gr, ar)
        self.assertEqual(r["errors"], [])
        pf, de = r["phases"]
        self.assertEqual(r["load_segments"], 1)
        self.assertAlmostEqual(pf["busy_ms"], 12.0)
        self.assertEqual(pf["classes_count"], {"gemv_bf16": 3, "lm_head": 3, "hc": 3})
        self.assertAlmostEqual(pf["classes_ms"]["lm_head"], 3.0)
        self.assertAlmostEqual(pf["idle_ms"], 4.0)
        self.assertEqual(de["classes_count"], {"gemv_nvfp4": 2, "memcpy_dtoh": 2})
        self.assertEqual(lg.cls("[CUDA memcpy Device-to-Device]", 0), "memcpy_dtod")
        self.assertEqual(lg.cls("[CUDA memset]", 0), "memset")
        self.assertEqual(de["kernels"], 2)
        self.assertEqual(de["api_count"], {"cuLaunchKernel": 2, "cuStreamSynchronize": 2})
        self.assertAlmostEqual(de["per_token_ms"], 3.0)

    def test_missing_gap_fails(self):
        run, gr, ar = self.build(extra_gap=False)
        r = lg.ledger(run, gr, ar)
        self.assertTrue(r["errors"])  # prefill and decode run together: one segment short (or a span over wall)

    def test_span_over_wall_fails(self):
        run, gr, ar = self.build()
        run["phases"][0]["wall_ms"] = 5.0
        self.assertTrue(any("over wall" in e for e in lg.ledger(run, gr, ar)["errors"]))

    def test_cli_reads_nsys_csv(self):
        run, _, _ = self.build()
        with tempfile.TemporaryDirectory() as d:
            g, h = self.build()[1:], None
            gp, hp, rp, op = (os.path.join(d, x) for x in ("g.csv", "h.csv", "run.json", "out.json"))
            # write the CSVs as nsys does (a note line before the header)
            rows_g = ["NOTE: some text", GPU_HEAD, gpu_row(0, MS, "[CUDA memset]")] + [gpu_row(400 * MS + i * MS, MS, "astral_q4_router") for i in range(3)] + [gpu_row(800 * MS, MS, "x_unknown")]
            rows_h = [API_HEAD, api_row(0, MS, "cuMemsetD8Async")] + [api_row(400 * MS, MS, "cuLaunchKernel"), api_row(800 * MS, MS, "cuLaunchKernel")]
            Path(gp).write_text("\n".join(rows_g) + "\n")
            Path(hp).write_text("\n".join(rows_h) + "\n")
            Path(rp).write_text(json.dumps({"gap_ms": 300, "phases": [{"name": "a", "tokens": 3, "launches": 3, "wall_ms": 3.5}, {"name": "b", "tokens": 1, "launches": 1, "wall_ms": 1.2}]}))
            p = subprocess.run([sys.executable, "-I", str(Path(lg.__file__)), rp, gp, hp, "--out", op], capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stdout[-2000:] + p.stderr)
            j = json.loads(Path(op).read_text())
            self.assertEqual([x["classes_count"] for x in j["phases"]], [{"moe_other": 3}, {"other": 1}])


if __name__ == "__main__":
    unittest.main()
