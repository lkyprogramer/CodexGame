import pathlib, sqlite3, sys, tempfile, unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "tools" / "t53"))
import t53_gaps as G  # noqa: E402


def db(path, rows):
    """rows: (name, start_ns, end_ns, stream); one prefill kernel first, then 5 decode steps of 48 split kernels."""
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE StringIds (id INTEGER, value TEXT)")
    c.execute("CREATE TABLE CUPTI_ACTIVITY_KIND_KERNEL (start INTEGER, end INTEGER, streamId INTEGER, shortName INTEGER)")
    names = {n: i for i, n in enumerate(sorted({r[0] for r in rows}))}
    c.executemany("INSERT INTO StringIds VALUES (?, ?)", [(i, n) for n, i in names.items()])
    c.executemany("INSERT INTO CUPTI_ACTIVITY_KIND_KERNEL VALUES (?, ?, ?, ?)", [(s, e, st, names[n]) for n, s, e, st in rows])
    c.commit(); c.close()


def steps(n=5, gap=1000, per=3):
    rows, t = [("astral_ink_attn_prefill", 0, 100, 7)], 1000
    for s in range(n):
        for k in range(48):
            for j in range(per):  # split, x, y: 500 ns long, "gap" ns apart
                name = ("astral_ink_attn_split", "astral_x", "astral_y")[j]
                rows.append((name, t, t + 500, 7)); t += 500 + gap
    return rows


class T53GapsTest(unittest.TestCase):
    def test_pair_and_totals(self):
        with tempfile.TemporaryDirectory() as d:
            f = d + "/a.sqlite"
            db(f, steps())
            dec, n = G.decode_rows(G.load(f))
            s = G.summarize(dec, n)
            self.assertAlmostEqual(s["steps"], 3)                                  # 5 steps, the first 2 dropped
            self.assertAlmostEqual(s["boundaries_per_step"], 48 * 3 - 1 / 3, places=2)  # the last pair of the last step has no successor
            self.assertTrue(all(abs(p["mean_us"] - 1.0) < 1e-9 for p in s["pairs"]))
            self.assertEqual({p["a"] for p in s["pairs"]}, {"astral_ink_attn_split", "astral_x", "astral_y"})
            self.assertAlmostEqual(s["gap_us"] / s["boundaries_per_step"], 1.0, places=6)
            self.assertEqual(sum(s["hist"].values()) > 0, True)

    def test_overlap_is_not_a_negative_gap(self):
        with tempfile.TemporaryDirectory() as d:
            f = d + "/a.sqlite"
            rows = steps(gap=-200)
            db(f, rows)
            dec, n = G.decode_rows(G.load(f))
            s = G.summarize(dec, n)
            self.assertEqual(s["gap_us"], 0.0)
            self.assertGreater(s["overlapped_pairs"], 100)

    def test_streams_are_separate(self):
        with tempfile.TemporaryDirectory() as d:
            f = d + "/a.sqlite"
            rows = [r if r[3] != 7 or r[0] == "astral_ink_attn_prefill" else r for r in steps(gap=100)]
            rows = [(n, s, e, 1 if i % 2 else 2) if i else (n, s, e, 7) for i, (n, s, e, _) in enumerate(rows)]
            db(f, rows)
            dec, n = G.decode_rows(G.load(f))
            g, _ = G.gaps(dec)
            self.assertTrue(all(x[0] in ("astral_ink_attn_split", "astral_x", "astral_y") for x in g))
            self.assertGreater(len(g), 0)

    def test_too_few_steps_is_an_error(self):
        with tempfile.TemporaryDirectory() as d:
            f = d + "/a.sqlite"
            db(f, steps(n=2))
            with self.assertRaises(SystemExit):
                G.decode_rows(G.load(f))


if __name__ == "__main__":
    unittest.main()
