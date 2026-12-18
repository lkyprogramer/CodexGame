#!/usr/bin/env python3
"""K22-N3 step 1 verdict (k22n3_contract.json) from an n3_s1.sh run directory: the rules of n2_s1_sum.py with N3's gains
(h at least 2% faster than base at 32,768 and at 130,944), the 112-case selftest of k22h 7d2f923 and no f16acc GEMM cases.
usage: n3_s1_sum.py RUN_DIR. Exit 0 for KEEP / NO_BENEFIT, 1 otherwise."""
import importlib.util
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("n2_s1_sum", Path(__file__).resolve().parent / "n2_s1_sum.py")
B = importlib.util.module_from_spec(spec)
spec.loader.exec_module(B)
B.GAIN_MID, B.GAIN_LONG, B.SELFTEST, B.F16ACC_CASES, B.LABEL = 0.02, 0.02, "112 / 112 cases passed", 0, "K22-N3 step 1"
verdict = B.verdict

if __name__ == "__main__":
    sys.exit(verdict(sys.argv[1]))
