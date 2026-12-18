#!/usr/bin/env python3
"""K22-N2c merge check verdict (k22n2c_contract.json merge_v3_0_142) from an n2cm_check.sh run directory.
PASS: pairs carry (f16), default and optout (f16 and kv8) byte-identical; selftest 117 / 117 with 2 f16acc cases; t45_sha exit 0;
the long-context GEMM check within 2 x the f32 chunking noise (mean and p99) at every KL length with at most one flip more than
the noise; the greedy tokens of each timed arm equal across rounds. Timing is informative.
usage: n2cm_sum.py RUN_DIR. Exit 0 for PASS."""
import re
import statistics
import sys
from pathlib import Path

WANT = {("f16", "carry"): 4, ("f16", "default"): 4, ("f16", "optout"): 4, ("kv8", "default"): 3, ("kv8", "optout"): 3}
SELFTEST, F16ACC_CASES = "117 / 117 cases passed", 2
KL_LENGTHS, KL_N, KL_NOISE = (8192, 130944), 1023, 2.0
LENGTHS, ROUNDS, ARMS = (2048, 32768, 130944, 200704), 3, ("base", "flip")
IDENT = re.compile(r"^ident (f16|kv8) (carry|default|optout): (\d+) files, (\d+) differ$")
DUMP = re.compile(r"^(f16|kv8) (\w+) rc=(\d+)$")
KLHEAD = re.compile(r"^== L (\d+) ")
KLROW = re.compile(r"^([01]) (\S+) n (\d+) mean ([0-9.eE+-]+) p99 ([0-9.eE+-]+) max ([0-9.eE+-]+) top1@0\.5 ([0-9.eE+-]+) flips@0\.5 (\d+)$")
TIME = re.compile(r"^(\d+) (base|flip) (\d+) rc=(\d+) prompt (\d+) tok in ([0-9.]+) s tok=([0-9a-f]+)$")
LABEL = "K22-N2c merge check"


def lines_of(p):
    return p.read_text().splitlines() if p.is_file() else []


def verdict(o):
    o = Path(o)
    bad, out, ident = [], [], {}
    for line in lines_of(o / "ident.txt"):
        line = line.strip()
        m, d = IDENT.match(line), DUMP.match(line)
        if m:
            ident[(m.group(1), m.group(2))] = (int(m.group(3)), int(m.group(4)))
        elif d and d.group(3) != "0":
            bad.append("dump: " + line)
    for k, n in WANT.items():
        if ident.get(k, (None,))[0] != n:
            bad.append(f"ident {k}: {ident.get(k)}, want {n} files")
    checks = lines_of(o / "checks.txt")
    if not any(c.startswith("selftest rc=") for c in checks) or not any(c.startswith("t45 rc=") for c in checks):
        bad.append("checks incomplete")
    kl, cur, klrc = {}, None, None
    for line in lines_of(o / "kl.txt"):
        line = line.strip()
        h, r = KLHEAD.match(line), KLROW.match(line)
        if h:
            cur = int(h.group(1))
        elif r and cur is not None:
            kl[(cur, int(r.group(1)))] = {"n": int(r.group(3)), "mean": float(r.group(4)), "p99": float(r.group(5)), "flips": int(r.group(8))}
        elif line.startswith("kl rc="):
            klrc = line[6:]
    if klrc != "0":
        bad.append(f"kl rc={klrc}")
    for L in KL_LENGTHS:
        for p in (0, 1):
            if kl.get((L, p), {}).get("n") != KL_N:
                bad.append(f"kl {L} pair {p} missing or short")
    runs = {}
    for line in lines_of(o / "time.txt"):
        m = TIME.match(line.strip())
        if not m:
            bad.append("time line: " + line)
            continue
        _, arm, L, rc, n, s, tok = m.groups()
        if rc != "0" or n != L:
            bad.append("time run: " + line)
        runs.setdefault(int(L), {}).setdefault(arm, []).append((float(s), tok))
    for L in LENGTHS:
        if any(len(runs.get(L, {}).get(a, [])) != ROUNDS for a in ARMS):
            bad.append(f"{L}: want {ROUNDS} runs per arm")
    if bad:
        print("\n".join(["INVALID: " + b for b in bad] + [f"{LABEL} verdict: INVALID"]))
        return 1
    for (md, p), (n, d) in sorted(ident.items()):
        out.append(f"ident {md} {p}: {n} files, {d} differ")
    st_ok = any(c.startswith("selftest rc=0 ") and c.endswith(SELFTEST) for c in checks) and f"f16acc cases {F16ACC_CASES}" in checks
    t45_ok = "t45 rc=0" in checks
    out.append(f"selftest {'ok' if st_ok else 'FAILED'}; t45_sha {'ok' if t45_ok else 'FAILED'}")
    kl_ok = True
    for L in KL_LENGTHS:
        dv, nz = kl[(L, 0)], kl[(L, 1)]
        ok = dv["mean"] <= KL_NOISE * nz["mean"] and dv["p99"] <= KL_NOISE * nz["p99"] and dv["flips"] <= nz["flips"] + 1
        kl_ok &= ok
        out.append(f"GEMM KL {L}: default mean {dv['mean']:.5f} p99 {dv['p99']:.4f} flips {dv['flips']}; noise mean {nz['mean']:.5f} "
                   f"p99 {nz['p99']:.4f} flips {nz['flips']}; ratio {dv['mean'] / nz['mean']:.2f} / {dv['p99'] / nz['p99']:.2f}: {'ok' if ok else 'FAILED'}")
    stable = all(len({t for _, t in runs[L][a]}) == 1 for L in LENGTHS for a in ARMS)
    for L in LENGTHS:
        b, f = (statistics.median(s for s, _ in runs[L][a]) for a in ARMS)
        out.append(f"{L} (informative): base {b:.3f} s, flip {f:.3f} s ({100 * (f / b - 1):+.2f}%)")
    out.append(f"tokens equal across rounds in each arm: {stable}")
    ok = st_ok and t45_ok and kl_ok and stable and all(d == 0 for _, d in ident.values())
    v = "PASS" if ok else "FAIL"
    out.append(f"{LABEL} verdict: {v}")
    print("\n".join(out))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(verdict(sys.argv[1]))
