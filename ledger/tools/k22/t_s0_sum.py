#!/usr/bin/env python3
"""K22-T step 0 verdict (k22t_s0_contract.json) from a t_s0.sh run directory. usage: t_s0_sum.py RUN_DIR
GO_T: 4,096-token chunks at least 3% faster (median of 3) at both 130,944 and 200,704 and every 200,704 run of them
peaking at most 23,500 MiB; NO_FIT: a 4,096 run failed or peaked above that; NO_BENEFIT otherwise; INVALID for missing or
failed default runs. Exit 0 for GO_T / NO_BENEFIT / NO_FIT, 1 for INVALID."""
import re
import statistics
import sys
from pathlib import Path

TIME = re.compile(r"^(\d) (t2048|t4096) (\d+) rc=(\d+) (?:prompt (\d+) tok in ([0-9.]+) s )?tok=([0-9a-f]+) peak_mib=(\d*)$")
LENGTHS, ROUNDS, GAIN, PEAK_MAX = (32768, 130944, 200704), 3, 0.03, 23500
LABEL = "K22-T step 0"


def verdict(o):
    o = Path(o)
    runs, bad = {}, []
    for line in (o / "time.txt").read_text().splitlines() if (o / "time.txt").is_file() else []:
        m = TIME.match(line.strip())
        if not m:
            bad.append("time line: " + line)
            continue
        i, arm, L, rc, n, s, tok, peak = m.groups()
        ok = rc == "0" and n == L and s is not None
        runs.setdefault(int(L), {}).setdefault(arm, []).append((ok, float(s) if s else None, tok, int(peak) if peak else None))
    for L in LENGTHS:
        r = runs.get(L, {})
        if len(r.get("t2048", [])) != ROUNDS or not all(x[0] for x in r["t2048"]):
            bad.append(f"{L}: want {ROUNDS} default runs, all rc=0")
        if len(r.get("t4096", [])) != ROUNDS:
            bad.append(f"{L}: want {ROUNDS} t4096 runs")
    if bad:
        print("\n".join(["INVALID: " + b for b in bad] + [f"{LABEL} verdict: INVALID"]))
        return 1
    lines, fit, gain = [], True, True
    for L in LENGTHS:
        d, t = runs[L]["t2048"], runs[L]["t4096"]
        md = statistics.median(x[1] for x in d)
        pd = max(x[3] or 0 for x in d)
        pt = max(x[3] or 0 for x in t)
        if not all(x[0] for x in t):
            fit = False
            lines.append(f"{L}: default {md:.3f} s (peak {pd} MiB); 4096 failed in {sum(not x[0] for x in t)} of {ROUNDS} runs (peak {pt} MiB)")
            continue
        mt = statistics.median(x[1] for x in t)
        toks = len({x[2] for x in d + t}) == 1
        lines.append(f"{L}: default {md:.3f} s (peak {pd} MiB), 4096 {mt:.3f} s ({100 * (mt / md - 1):+.2f}%, peak {pt} MiB); tokens equal: {toks}")
        if L in (130944, 200704) and md - mt < GAIN * md:
            gain = False
        if L == 200704 and pt > PEAK_MAX:
            fit = False
    logits = (o / "logits.txt").read_text().strip() if (o / "logits.txt").is_file() else "logits: missing"
    lines.append(logits)
    v = "NO_FIT" if not fit else ("GO_T" if gain else "NO_BENEFIT")
    lines.append(f"{LABEL} verdict: {v}")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(verdict(sys.argv[1]))
