#!/usr/bin/env python3
"""K22-A step 2a step 1b verdict (k22a2_s1b_contract.json) from an a2_s1b.sh run directory. Per length (8192 over 8 windows,
130944 over 3), on the pooled positions (1023 per window) of the pairs f16 = kv8 (0), f16 = kv8h (1, int8 Q K^T) and
f16 = f16t1k (2, noise):
  FAIL if i8 KL mean > 2 x noise's, i8 KL p99 > 2 x noise's, i8 KL mean > 1.25 x kv8's, or, over the positions whose reference
  margin is >= 0.5, b - c > max(1, 2 sqrt(b + c)) with b = kv8 agrees with f16 and i8 does not, c = the reverse (paired sign
  test at about two standard deviations);
  INVALID if a step's rc is not 0, a window or its per-position file is missing, or a pair has other than 1023 positions.
p99 is the nearest-rank 99th percentile. usage: a2_s1b_sum.py RUN_DIR. Exit 0 for PASS, 1 otherwise."""
import json
import math
import sys
from pathlib import Path

LABEL = "K22-A step 2a step 1b verdict: "
WINDOWS = {8192: (38000, 76000, 114000, 152000, 190000, 228000, 266000, 302000), 130944: (30000, 100000, 179000)}
STEPS = ("base", "f16", "kv8", "kv8h", "f16t1k", "kld", "pos")
N = 1023


def p99(v):
    s = sorted(v)
    return s[max(0, math.ceil(0.99 * len(s)) - 1)]


def verdict(o):
    o = Path(o)
    bad, fail = [], []
    rc = {}
    f = o / "rc.txt"
    for line in (f.read_text().splitlines() if f.is_file() else []):
        w = line.split()
        if len(w) == 3 and w[2].startswith("rc="):
            rc[(w[0], w[1])] = w[2][3:]
    if not f.is_file():
        bad.append("rc.txt missing")
    for L, ws in WINDOWS.items():
        kl, ag, mr = ([], [], []), ([], [], []), []
        for w in ws:
            t = f"{L}-{w}"
            for s in STEPS:
                if rc.get((t, s)) != "0":
                    bad.append(f"{t} {s} rc={rc.get((t, s), 'missing')}")
            p = o / f"pos{t}.json"
            if not p.is_file():
                bad.append(f"{t}: per-position file missing")
                continue
            d = json.loads(p.read_text())
            if len(d["ref_margin"]) != N or any(len(d["kl"][i]) != N or len(d["agree"][i]) != N for i in range(3)):
                bad.append(f"{t}: not {N} positions in every pair")
                continue
            mr += d["ref_margin"]
            for i in range(3):
                kl[i].extend(d["kl"][i])
                ag[i].extend(d["agree"][i])
        if not mr:
            continue
        mean = [sum(k) / len(k) for k in kl]
        q99 = [p99(k) for k in kl]
        hi = [m >= 0.5 for m in mr]
        flips = [sum(1 for h, a in zip(hi, ag[i]) if h and not a) for i in range(3)]
        b = sum(1 for h, a0, a1 in zip(hi, ag[0], ag[1]) if h and a0 and not a1)
        c = sum(1 for h, a0, a1 in zip(hi, ag[0], ag[1]) if h and a1 and not a0)
        lim = max(1.0, 2 * math.sqrt(b + c))
        why = []
        if mean[1] > 2 * mean[2]:
            why.append("mean > 2 x noise")
        if q99[1] > 2 * q99[2]:
            why.append("p99 > 2 x noise")
        if mean[1] > 1.25 * mean[0]:
            why.append("mean > 1.25 x kv8")
        if b - c > lim:
            why.append("b - c > limit")
        fail += [f"{L}: {x}" for x in why]
        print(f"L {L} ({len(ws)} windows, {len(mr)} positions, {sum(hi)} with margin >= 0.5): "
              f"kv8 mean {mean[0]:.5f} p99 {q99[0]:.4f} flips {flips[0]}; i8 mean {mean[1]:.5f} p99 {q99[1]:.4f} flips {flips[1]}; "
              f"noise mean {mean[2]:.5f} p99 {q99[2]:.4f} flips {flips[2]}; i8 / noise {mean[1] / mean[2]:.2f} / {q99[1] / q99[2]:.2f}, "
              f"i8 / kv8 {mean[1] / mean[0]:.2f}; paired flips b {b} c {c}, b - c {b - c} (limit {lim:.2f}): {'FAILED' if why else 'ok'}")
    for x in bad:
        print("INVALID:", x)
    for x in fail:
        print("FAIL:", x)
    v = "INVALID" if bad else "FAIL" if fail else "PASS"
    print(LABEL + v)
    return 0 if v == "PASS" else 1


if __name__ == "__main__":
    sys.exit(verdict(sys.argv[1]))
