#!/usr/bin/env python3
"""K22-I verdict (k22i_contract.json): the K22-B rules of k22b_sum.py with K22-I's gains (not slower at 2048, 1.0% at
32768, no slowdown at 130944) and the 115-case selftest of k22i-elem 06a8500 (main 7bdc123's 112 + 3 ctrl_rms_q8 cases).
usage: k22i_sum.py RUN_DIR. Exit 0 for KEEP / NO_BENEFIT, 1 otherwise."""
import importlib.util
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("k22b_sum", Path(__file__).resolve().parent / "k22b_sum.py")
B = importlib.util.module_from_spec(spec)
spec.loader.exec_module(B)
B.LABEL, B.GAIN_SHORT, B.GAIN_MID, B.SELFTEST = "K22-I", 0.0, 0.010, "115 / 115 cases passed"
verdict = B.verdict

if __name__ == "__main__":
    sys.exit(verdict(sys.argv[1]))
