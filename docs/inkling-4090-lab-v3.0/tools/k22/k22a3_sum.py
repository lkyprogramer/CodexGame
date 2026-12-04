#!/usr/bin/env python3
"""K22-A3 verdict (k22a3_contract.json) from a k22a_s1.sh run directory (K22_LENGTHS='130944 200704', K22_ROUNDS=5).
Bit-identical candidate: every prefill logits file (f16 4, KV8 3) equal, selftest 117 / 117 (main 4a2d128's count),
t45_sha, the same tokens in every timed run; KEEP needs median gains of 1.5% at 130,944 and 2.0% at 200,704.
usage: k22a3_sum.py RUN_DIR. Exit 0 for KEEP / NO_BENEFIT, 1 otherwise."""
import re
import statistics
import sys
from pathlib import Path

TIME = re.compile(r"^(\d) (base|cand) (\d+) rc=(\d+) prompt (\d+) tok in ([0-9.]+) s tok=([0-9a-f]+)$")
GAINS, ROUNDS = {130944: 0.015, 200704: 0.020}, 5
SELFTEST, LABEL = "117 / 117 cases passed", "K22-A3"


def verdict(o):
    o = Path(o)
    lines, bad = [], []
    ident = {}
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
        i, arm, L, rc, n, s, tok = m.groups()
        if rc != "0" or n != L:
            bad.append("time run: " + line)
        runs.setdefault(int(L), {}).setdefault(arm, []).append((float(s), tok))
    if ident.get("f16", (0, 0))[0] != 4 or ident.get("kv8", (0, 0))[0] != 3:
        bad.append(f"ident incomplete: {ident}")
    for L in GAINS:
        if any(len(runs.get(L, {}).get(a, [])) != ROUNDS for a in ("base", "cand")):
            bad.append(f"{L}: want {ROUNDS} runs per arm")
    if bad:
        print("\n".join(["INVALID: " + b for b in bad] + [f"{LABEL} verdict: INVALID"]))
        return 1
    lines.append("ident: " + ", ".join(f"{k} {n} files, {d} differ" for k, (n, d) in sorted(ident.items())))
    lines.append(f"selftest {'ok' if st_ok else 'FAILED'}; t45_sha {'ok' if t45_ok else 'FAILED'}")
    tok_ok = all(len({t for a in r.values() for _, t in a}) == 1 for r in runs.values())
    gain_ok = True
    for L in sorted(GAINS):
        b, c = [s for s, _ in runs[L]["base"]], [s for s, _ in runs[L]["cand"]]
        mb, mc = statistics.median(b), statistics.median(c)
        spread = max(max(b) - min(b), max(c) - min(c))
        ok = mb - mc >= GAINS[L] * mb
        gain_ok &= ok
        lines.append(f"{L}: prefill base {mb:.3f} s, candidate {mc:.3f} s ({100 * (mc / mb - 1):+.2f}%, gate -{100 * GAINS[L]:.1f}%: {'met' if ok else 'not met'}), "
                     f"spread {spread:.3f} s; runs base {b}, candidate {c}")
    lines.append(f"tokens equal in every timed run: {tok_ok}")
    if any(d for _, d in ident.values()) or not st_ok or not t45_ok or not tok_ok:
        v = "FAIL"
    else:
        v = "KEEP" if gain_ok else "NO_BENEFIT"
    lines.append(f"{LABEL} verdict: {v}")
    print("\n".join(lines))
    return 0 if v in ("KEEP", "NO_BENEFIT") else 1


if __name__ == "__main__":
    sys.exit(verdict(sys.argv[1]))
