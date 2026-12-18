from contextlib import closing
import json
import pathlib
import sqlite3
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "tools" / "t53"))
import t53_gaps as G  # noqa: E402


def db(path, rows):
    with closing(sqlite3.connect(path)) as c, c:
        c.execute("CREATE TABLE StringIds (id INTEGER, value TEXT)")
        c.execute("CREATE TABLE CUPTI_ACTIVITY_KIND_KERNEL (start INTEGER, end INTEGER, "
                  "globalPid INTEGER, deviceId INTEGER, contextId INTEGER, streamId INTEGER, "
                  "correlationId INTEGER, graphNodeId INTEGER, shortName INTEGER)")
        kernels, copies = [r for r in rows if not r.copy], [r for r in rows if r.copy]
        names = {n: i for i, n in enumerate(sorted({r.name for r in kernels}))}
        c.executemany("INSERT INTO StringIds VALUES (?, ?)", [(i, n) for n, i in names.items()])
        c.executemany("INSERT INTO CUPTI_ACTIVITY_KIND_KERNEL VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                      [(*r[1:9], names[r.name]) for r in kernels])
        if copies:
            c.execute("CREATE TABLE CUPTI_ACTIVITY_KIND_MEMCPY (start INTEGER, end INTEGER, globalPid INTEGER, "
                      "deviceId INTEGER, contextId INTEGER, streamId INTEGER, correlationId INTEGER, graphNodeId INTEGER)")
            c.executemany("INSERT INTO CUPTI_ACTIVITY_KIND_MEMCPY VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                          [tuple(r[1:9]) for r in copies])


def steps(n=5, internal=100, between=300000):
    rows = [G.Kernel(G.PREFILL[0], 0, 100, 42, 0, 1, 7, 10, None)]
    t = 1000
    for i in range(n):
        for j in range(96):
            name = G.STEP if not j % 2 else "astral_epilogue"
            rows.append(G.Kernel(name, t, t + 500, 42, 0, 1, 7, 100 + i, 1 + j))
            t += 500 + internal
        t += between
    return rows


class T53GapsTest(unittest.TestCase):
    def test_inter_replay_wait_is_not_fusion_credit(self):
        with tempfile.TemporaryDirectory() as d:
            f = pathlib.Path(d) / "replays.sqlite"
            db(f, steps())
            out = f.with_suffix(".json")
            q = subprocess.run([sys.executable, G.__file__, str(f), "--json", str(out)],
                               check=True, capture_output=True, text=True)
            r = json.loads(out.read_text())
            self.assertEqual(r["steps"], 3)
            self.assertAlmostEqual(r["gap_us"], 9.5)
            self.assertEqual(r["boundaries_per_step"], 95)
            self.assertAlmostEqual(r["inter_replay"]["gap_us"], 200.0666666667)
            self.assertEqual(r["inter_replay"]["boundaries"], 2)
            self.assertTrue(all(p["mean_us"] == 0.1 for p in r["pairs"]))
            self.assertIn("excluded from fusion ranking", q.stdout)

    def test_graph_memcpy_is_an_operation_not_a_gap(self):
        # A 900 ns copy node between kernel 1 and kernel 2 of every replay, 50 ns apart from both.
        rows, shift = [], 0
        for r in steps():
            rows.append(r._replace(start=r.start + shift, end=r.end + shift))
            if r.node == 1:
                shift += 900
                rows.append(G.Kernel("memcpy", rows[-1].end + 50, rows[-1].end + 950, 42, 0, 1, 7, r.launch, 1000, True))
        host = G.Kernel("memcpy", 10, 20, 42, 0, 1, 7, 99, 0, True)  # not a graph node: ignored
        with tempfile.TemporaryDirectory() as d:
            f = pathlib.Path(d) / "copy.sqlite"
            db(f, rows + [host])
            loaded = G.load(f)
            self.assertEqual(sum(r.copy for r in loaded), 5)
            s = G.summarize(G.decode_replays(loaded))
        self.assertAlmostEqual(s["gap_us"], 9.5)               # without the copy node it would be 10.4
        self.assertAlmostEqual(s["copy_us"], 0.9)
        self.assertEqual(s["kernels_per_step"], 96)
        self.assertEqual(s["boundaries_per_step"], 96)
        self.assertIn((G.STEP, "memcpy"), {(p["a"], p["b"]) for p in s["pairs"]})
        self.assertAlmostEqual(s["busy_us"], 48.0)

    def test_kernel_durations_are_reported(self):
        s = G.summarize(G.decode_replays(steps()))
        k = {x["name"]: x for x in s["kernels"]}
        self.assertEqual(set(k), {G.STEP, "astral_epilogue"})
        self.assertEqual((k[G.STEP]["per_step"], k[G.STEP]["min_us"], k[G.STEP]["median_us"]), (48, 0.5, 0.5))

    def test_warmup_discards_two_complete_replays(self):
        rows = steps()
        retained = G.decode_replays(rows)
        self.assertEqual([g[0].launch for g in retained], [102, 103, 104])
        self.assertTrue(all(len(g) == 96 for g in retained))

    def test_overlap_is_not_a_negative_gap(self):
        s = G.summarize(G.decode_replays(steps(internal=-200)))
        self.assertEqual(s["gap_us"], 0.0)
        self.assertEqual(s["overlapped_pairs"], 95)

    def test_trace_requires_one_plain_stream(self):
        rows = steps()
        rows[-1] = rows[-1]._replace(stream=8)
        with self.assertRaisesRegex(ValueError, "multiple decode"):
            G.decode_replays(rows)

    def test_rejects_too_few_complete_replays(self):
        with self.assertRaisesRegex(ValueError, "too few"):
            G.decode_replays(steps(n=2))

    def test_rejects_partial_tail_even_with_all_split_nodes(self):
        with self.assertRaisesRegex(ValueError, "node set changed"):
            G.decode_replays(steps()[:-1])
        with self.assertRaisesRegex(ValueError, "47 split kernels"):
            G.decode_replays(steps()[:-2])

    def test_rejects_unlabeled_decode_and_ambiguous_ids(self):
        rows = steps()
        rows[1] = rows[1]._replace(node=None)
        with self.assertRaisesRegex(ValueError, "lacks graph launch/node"):
            G.decode_replays(rows)
        rows = steps()
        rows[-1] = rows[-1]._replace(node=rows[-2].node)
        with self.assertRaisesRegex(ValueError, "duplicate graph node"):
            G.decode_replays(rows)

    def test_decode_only_must_be_explicit(self):
        rows = steps()
        with self.assertRaisesRegex(ValueError, "no prefill"):
            G.decode_replays(rows[1:])
        with self.assertRaisesRegex(ValueError, "prefill present"):
            G.decode_replays(rows, decode_only=True)
        self.assertEqual(len(G.decode_replays(rows[1:], decode_only=True)), 3)

    def test_missing_correlation_schema_is_an_error(self):
        with tempfile.TemporaryDirectory() as d:
            f = pathlib.Path(d) / "legacy.sqlite"
            with closing(sqlite3.connect(f)) as c, c:
                c.execute("CREATE TABLE CUPTI_ACTIVITY_KIND_KERNEL (start INTEGER, end INTEGER)")
            with self.assertRaisesRegex(ValueError, "missing kernel replay columns"):
                G.load(f)


if __name__ == "__main__":
    unittest.main()
