#!/usr/bin/env python3
"""K22-H verdict (k22h_contract.json): the K22-B rules of k22b_sum.py with K22-H's gains (not slower at 2048, 1.5% at
32768, no slowdown at 130944) and the 112-case selftest of main 7bdc123. usage: k22h_sum.py RUN_DIR.
Exit 0 for KEEP / NO_BENEFIT, 1 otherwise."""
import importlib.util
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("k22b_sum", Path(__file__).resolve().parent / "k22b_sum.py")
B = importlib.util.module_from_spec(spec)
spec.loader.exec_module(B)
B.LABEL, B.GAIN_SHORT, B.GAIN_MID, B.SELFTEST = "K22-H", 0.0, 0.015, "112 / 112 cases passed"
verdict = B.verdict

if __name__ == "__main__":
    sys.exit(verdict(sys.argv[1]))
