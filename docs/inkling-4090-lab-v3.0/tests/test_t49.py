import importlib.util, pathlib, unittest
try:
    import numpy as np
except ImportError:
    np = None

T = pathlib.Path(__file__).resolve().parent.parent / "tools" / "t49" / "t49.py"


@unittest.skipIf(np is None, "numpy not available")
class T49(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        s = importlib.util.spec_from_file_location("t49", T)
        cls.m = importlib.util.module_from_spec(s)
        s.loader.exec_module(cls.m)

    IDS = [200002, 200004, 5, 200010, 200000, 200004, 6, 200010, 200001, 200008, 7, 8, 200004, 9, 10, 200010, 200006]

    def test_labels(self):
        lab = list(self.m.labels(self.IDS, 8))
        self.assertEqual(lab[:8], ["prompt"] * 8)
        self.assertEqual(lab[8:], ["control", "control", "thinking", "thinking", "control", "final", "final", "control", "control"])

    def test_target_is_the_predicted_token(self):
        # position p predicts token p + 1: the last thinking token (index 11) is predicted from 10,
        # the marker at 12 from 11, the first final token (13) from 12.
        g = list(self.m.group_of([9, 10, 11, 12], self.IDS, 8))
        self.assertEqual(g, ["thinking", "thinking", "control", "final"])

    def test_no_position_past_the_end(self):
        with self.assertRaises(ValueError):
            self.m.group_of([len(self.IDS) - 1], self.IDS, 8)

    def test_tool_channel_and_turn_end(self):
        ids = [200001, 200049, 3, 200010, 4]
        self.assertEqual(list(self.m.labels(ids, 0)), ["control", "control", "tool", "control", "other"])


if __name__ == "__main__":
    unittest.main()
