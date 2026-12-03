#!/usr/bin/env python3
"""K22-G + K22-E merge validation (k22ge_merge_contract.json): the K22-B rules of k22b_sum.py with no required gain
(the candidate must not be slower than main at 2048 and 32768, nor beyond the spread at 130944) and the 112-case
selftest. usage: k22ge_sum.py RUN_DIR. Exit 0 for KEEP / NO_BENEFIT, 1 otherwise."""
import importlib.util
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("k22b_sum", Path(__file__).resolve().parent / "k22b_sum.py")
B = importlib.util.module_from_spec(spec)
spec.loader.exec_module(B)
B.LABEL, B.GAIN_SHORT, B.GAIN_MID, B.SELFTEST = "K22-G+E merge", 0.0, 0.0, "112 / 112 cases passed"
verdict = B.verdict

if __name__ == "__main__":
    sys.exit(verdict(sys.argv[1]))
