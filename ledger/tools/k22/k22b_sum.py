#!/usr/bin/env python3
"""K22-B verdict (k22b_contract.json) from a k22a_s1.sh run directory (K22_LENGTHS="2048 32768 130944", K22_ROUNDS=5).
usage: k22b_sum.py RUN_DIR. Exit 0 for KEEP / NO_BENEFIT, 1 otherwise."""
import re
import statistics
import sys
from pathlib import Path

TIME = re.compile(r"^(\d+) (base|cand) (\d+) rc=(\d+) prompt (\d+) tok in ([0-9.]+) s tok=([0-9a-f]+)$")
LENGTHS, ROUNDS = (2048, 32768, 130944), 5
GAIN_SHORT, GAIN_MID = 0.03, 0.015
LABEL = "K22-B"   # k22c_sum.py reuses this module with its own label and gains
SELFTEST = "110 / 110 cases passed"   # the candidate's whole selftest (k22e_sum.py: 112 cases)


def verdict(o):
    o = Path(o)
    bad, lines, ident = [], [], {}
    for line in (o / "ident.txt").read_text().splitlines() if (o / "ident.txt").is_file() else []:
        m = re.match(r"ident (\w+): (\d+) files, (\d+) differ", line)
        if m:
            ident[m.group(1)] = (int(m.group(2)), int(m.group(3)))
        elif " rc=" in line and not line.endswith("rc=0"):
            bad.append("dump: " + line)
    checks = (o / "checks.txt").read_text() if (o / "checks.txt").is_file() else ""
    st_ok = "selftest rc=0" in checks and SELFTEST in checks
    t45_ok = "t45 rc=0" in checks
    runs = {}
    for line in (o / "time.txt").read_text().splitlines() if (o / "time.txt").is_file() else []:
        m = TIME.match(line.strip())
        if not m:
            bad.append("time line: " + line)
            continue
        _, arm, L, rc, n, s, tok = m.groups()
        if rc != "0" or n != L:
            bad.append("time run: " + line)
        runs.setdefault(int(L), {}).setdefault(arm, []).append((float(s), tok))
    if set(ident) != {"f16", "kv8"} or any(n == 0 for n, _ in ident.values()):
        bad.append(f"ident incomplete: {ident}")
    for L in LENGTHS:
        if any(len(runs.get(L, {}).get(a, [])) != ROUNDS for a in ("base", "cand")):
            bad.append(f"{L}: want {ROUNDS} runs per arm")
    if bad:
        print("\n".join(["INVALID: " + b for b in bad] + [f"{LABEL} verdict: INVALID"]))
        return 1
    lines.append("ident: " + ", ".join(f"{k} {n} files, {d} differ" for k, (n, d) in sorted(ident.items())))
    lines.append(f"selftest {'ok' if st_ok else 'FAILED'}; t45_sha {'ok' if t45_ok else 'FAILED'}")
    tok_ok = all(len({t for a in runs[L].values() for _, t in a}) == 1 for L in LENGTHS)
    stats = {}
    for L in LENGTHS:
        b, c = [s for s, _ in runs[L]["base"]], [s for s, _ in runs[L]["cand"]]
        mb, mc = statistics.median(b), statistics.median(c)
        spread = max(max(b) - min(b), max(c) - min(c))
        stats[L] = (mb, mc, spread)
        lines.append(f"{L}: prefill base {mb:.3f} s, candidate {mc:.3f} s ({100 * (mc / mb - 1):+.2f}%), spread {spread:.3f} s")
    lines.append(f"tokens equal in every timed run: {tok_ok}")
    if any(d for _, d in ident.values()) or not st_ok or not t45_ok or not tok_ok:
        v = "FAIL"
    else:
        (sb, sc, _), (mb, mc, _), (lb, lc, ls) = (stats[L] for L in LENGTHS)
        keep = sb - sc >= GAIN_SHORT * sb and mb - mc >= GAIN_MID * mb and lc <= lb + ls
        v = "KEEP" if keep else "NO_BENEFIT"
    lines.append(f"{LABEL} verdict: {v}")
    print("\n".join(lines))
    return 0 if v in ("KEEP", "NO_BENEFIT") else 1


if __name__ == "__main__":
    sys.exit(verdict(sys.argv[1]))
