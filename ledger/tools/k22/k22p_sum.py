#!/usr/bin/env python3
"""K22-P verdict (k22p_contract.json): k22a3_sum.py's rules (every prefill logits file byte-identical, selftest,
t45_sha, the same tokens in every timed run) with K22-P's lengths and gains (32,768 at least 2.0% faster, 130,944
1.5%, 200,704 1.0%) and selftest 119 / 119 (main 4a2d128's 117 + 2 group cases).
usage: k22p_sum.py RUN_DIR. Exit 0 for KEEP / NO_BENEFIT, 1 otherwise."""
import importlib.util
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("k22a3_sum", Path(__file__).resolve().parent / "k22a3_sum.py")
B = importlib.util.module_from_spec(spec)
spec.loader.exec_module(B)
B.GAINS, B.SELFTEST, B.LABEL = {32768: 0.020, 130944: 0.015, 200704: 0.010}, "119 / 119 cases passed", "K22-P"
verdict = B.verdict

if __name__ == "__main__":
    sys.exit(verdict(sys.argv[1]))
