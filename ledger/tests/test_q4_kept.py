"""q4_kept (tools/q4/q4_kept.py): legal kept-block files are accepted, and each kind of bad evidence is rejected,
including the two counterexamples that passed the Q4-10a comparator before v3.0.193 (missing file, all counts 0)."""
import array, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "q4"))
import q4_kept  # noqa: E402

N, K = 64, 4


def legal(n=N, k=K):
    """Keeps blocks 0 .. k-2 and the newest complete block once more than k are visible."""
    out = []
    for p in range(n):
        nb = (p + 1) // 4
        out.append(list(range(nb)) if nb <= k else list(range(k - 1)) + [nb - 1])
    return out


def write(path, lists, extra=()):
    a = array.array("I")
    for ids in lists:
        a.append(len(ids))
        a.extend(ids)
    a.extend(extra)
    Path(path).write_bytes(a.tobytes())


class Kept(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = Path(self.tmp.name) / "k.u32"

    def tearDown(self):
        self.tmp.cleanup()

    def load(self, lists, **kw):
        write(self.p, lists, **kw)
        return q4_kept.load(str(self.p), N, k=K)

    def test_legal_file_and_compare(self):
        s, probs = self.load(legal())
        self.assertEqual(probs, [])
        self.assertEqual(len(s), N)
        self.assertEqual(q4_kept.active(s), sum(1 for p in range(N) if (p + 1) // 4 > K))
        g = q4_kept.compare(s, s, 0.995, 2)
        self.assertTrue(g["pass"])
        self.assertEqual(g["kept_same_fraction"], 1.0)

    def test_missing_file(self):
        s, probs = q4_kept.load(str(self.p), N, k=K)
        self.assertIsNone(s)
        self.assertTrue(probs[0].startswith("missing"))

    def test_all_counts_zero(self):
        s, probs = self.load([[] for _ in range(N)])
        self.assertIsNone(s)
        self.assertIn("blocks kept, want", probs[0])

    def test_repeated_and_invisible_ids(self):
        bad = legal()
        bad[40] = [0, 0, 1, 9]
        s, probs = self.load(bad)
        self.assertIsNone(s)
        self.assertTrue(any("repeats" in q for q in probs))
        bad = legal()
        bad[40] = [0, 1, 2, 10]  # token 40 sees blocks 0 .. 9
        s, probs = self.load(bad)
        self.assertTrue(any("not visible" in q for q in probs))

    def test_wrong_length(self):
        s, probs = self.load(legal()[:-1])
        self.assertIsNone(s)
        self.assertIn("ends after", probs[0])
        s, probs = self.load(legal(), extra=(7,))
        self.assertIsNone(s)
        self.assertIn("after token", probs[0])

    def test_no_selection_fails_compare(self):
        short = legal()[:16]  # no token sees more than K blocks: selection never drops anything
        g = q4_kept.compare([frozenset(x) for x in short], [frozenset(x) for x in short], 0.995, 2)
        self.assertFalse(g["pass"])
        self.assertEqual(g["selection_active_tokens"], 0)

    def test_qsa_layers(self):
        self.assertEqual([l for l in range(40) if q4_kept.is_qsa(l)], list(range(3, 40, 4)))


if __name__ == "__main__":
    unittest.main()
