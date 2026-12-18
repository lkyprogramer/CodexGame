#!/usr/bin/env python3
"""K22-A step 2a step 1 verdict (k22a2_s1_contract.json) from an a2_s1.sh run directory: n3l_s1_sum.py's rules unchanged, applied
to the int8 Q K^T mode (its h arm and its kv8h KL pair are ASTRAL_ATTN_QK=i8; its kv8 reference is K22-N3L's default kernel). The
base and candidate descend from K22-N2c's default switch (23b9c11), whose selftest has 117 cases, 2 of them f16acc GEMM cases.
usage: a2_s1_sum.py RUN_DIR. Exit 0 for KEEP / NO_BENEFIT, 1 otherwise."""
import importlib.util
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("n3l_s1_sum", Path(__file__).resolve().parent / "n3l_s1_sum.py")
N = importlib.util.module_from_spec(spec)
spec.loader.exec_module(N)
N.LABEL = "K22-A step 2a step 1"
N.SELFTEST, N.F16ACC_CASES = "117 / 117 cases passed", 2
verdict = N.verdict

if __name__ == "__main__":
    sys.exit(verdict(sys.argv[1]))
