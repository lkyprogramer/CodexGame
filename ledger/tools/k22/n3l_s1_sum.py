#!/usr/bin/env python3
"""K22-N3L step 1 verdict (k22n3l_contract.json) from an n3l_s1.sh run directory: n2_s1_sum.py's parsing, four lengths, the
f16-manifest h pair byte-identical (the kv8 mode must not touch f16 K/V), and the T44 long-context KL check.
usage: n3l_s1_sum.py RUN_DIR. Exit 0 for KEEP / NO_BENEFIT, 1 otherwise."""
import importlib.util
import re
import statistics
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("n2_s1_sum", Path(__file__).resolve().parent / "n2_s1_sum.py")
B = importlib.util.module_from_spec(spec)
spec.loader.exec_module(B)
LENGTHS, ROUNDS, ARMS = (2048, 32768, 130944, 200704), 5, ("base", "cand", "h")
LONG, GAIN_LONG = (130944, 200704), 0.03       # h at least 3% faster than base at both
KL_LENGTHS, KL_N = (8192, 130944), 1023
KL_NOISE, KL_KV8 = 2.0, 1.25                   # kv8h against f16t1k (mean, p99) and against kv8 (mean)
SELFTEST, F16ACC_CASES = "115 / 115 cases passed", 0
KLHEAD = re.compile(r"^== L (\d+) ")
KLROW = re.compile(r"^([012]) (\S+) n (\d+) mean ([0-9.eE+-]+) p99 ([0-9.eE+-]+) max ([0-9.eE+-]+) top1@0\.5 ([0-9.eE+-]+) flips@0\.5 (\d+)$")
LABEL = "K22-N3L step 1"


def kl_of(o):
    rows, cur, rc = {}, None, None
    for line in B.lines_of(o / "kl.txt"):
        line = line.strip()
        h, r = KLHEAD.match(line), KLROW.match(line)
        if h:
            cur = int(h.group(1))
        elif r and cur is not None:
            rows[(cur, int(r.group(1)))] = {"n": int(r.group(3)), "mean": float(r.group(4)), "p99": float(r.group(5)), "flips": int(r.group(8))}
        elif line.startswith("kl rc="):
            rc = line[6:]
    return rows, rc


def verdict(o):
    o = Path(o)
    bad, out, ident, hdiff = [], [], {}, []
    for line in B.lines_of(o / "ident.txt"):
        line = line.strip()
        m, d, h = B.IDENT.match(line), B.DUMP.match(line), B.HDIFF.match(line)
        if m:
            ident[(m.group(1), m.group(2))] = (int(m.group(3)), int(m.group(4)))
        elif d and d.group(3) != "0":
            bad.append("dump: " + line)
        elif h:
            hdiff.append((h.group(1), float(h.group(3)), h.group(4) == "True"))
    checks = B.lines_of(o / "checks.txt")
    st_ok = any(c.startswith("selftest rc=0 ") and c.endswith(SELFTEST) for c in checks) and f"f16acc cases {F16ACC_CASES}" in checks
    t45_ok = "t45 rc=0" in checks
    runs = {}
    for line in B.lines_of(o / "time.txt"):
        m = B.TIME.match(line.strip())
        if not m:
            bad.append("time line: " + line)
            continue
        _, arm, L, rc, n, s, tok = m.groups()
        if rc != "0" or n != L:
            bad.append("time run: " + line)
        runs.setdefault(int(L), {}).setdefault(arm, []).append((float(s), tok))
    if set(ident) != {(md, p) for md in ("f16", "kv8") for p in ("default", "h")} or any(n == 0 for n, _ in ident.values()):
        bad.append(f"ident incomplete: {sorted(ident)}")
    if set(runs) != set(LENGTHS):
        bad.append(f"lengths {sorted(runs)}, want {list(LENGTHS)}")
    for L in LENGTHS:
        if any(len(runs.get(L, {}).get(a, [])) != ROUNDS for a in ARMS):
            bad.append(f"{L}: want {ROUNDS} runs per arm")
    kl, klrc = kl_of(o)
    if klrc != "0":
        bad.append(f"kl rc={klrc}")
    for L in KL_LENGTHS:
        for p in (0, 1, 2):
            if (L, p) not in kl or kl[(L, p)]["n"] != KL_N:
                bad.append(f"kl {L} pair {p} missing or short")
    if bad:
        print("\n".join(["INVALID: " + b for b in bad] + [f"{LABEL} verdict: INVALID"]))
        return 1
    out.append("ident: " + ", ".join(f"{md} {p} {n} files, {d} differ" for (md, p), (n, d) in sorted(ident.items())))
    if hdiff:
        out.append("kv8-mode vs default logits (informative): " + "; ".join(f"{n} max |d| {d:.3g} argmax {'same' if a else 'DIFFERENT'}" for n, d, a in hdiff))
    out.append(f"selftest {'ok' if st_ok else 'FAILED'}; t45_sha {'ok' if t45_ok else 'FAILED'}")
    kl_ok = True
    for L in KL_LENGTHS:
        k8, kh, nz = kl[(L, 0)], kl[(L, 1)], kl[(L, 2)]
        ok = (kh["mean"] <= KL_NOISE * nz["mean"] and kh["p99"] <= KL_NOISE * nz["p99"] and kh["mean"] <= KL_KV8 * k8["mean"]
              and kh["flips"] <= max(k8["flips"], nz["flips"]))
        kl_ok &= ok
        out.append(f"KL {L}: kv8 mean {k8['mean']:.5f} p99 {k8['p99']:.4f} flips {k8['flips']}; kv8h mean {kh['mean']:.5f} p99 {kh['p99']:.4f} flips {kh['flips']}; "
                   f"noise mean {nz['mean']:.5f} p99 {nz['p99']:.4f} flips {nz['flips']}; kv8h/noise {kh['mean'] / nz['mean']:.2f} / {kh['p99'] / nz['p99']:.2f}, "
                   f"kv8h/kv8 {kh['mean'] / k8['mean']:.2f}: {'ok' if ok else 'FAILED'}")
    tok_arm = all(len({t for _, t in runs[L][a]}) == 1 for L in LENGTHS for a in ARMS)
    stats = {}
    for L in LENGTHS:
        med = {a: statistics.median(s for s, _ in runs[L][a]) for a in ARMS}
        spread = max(max(s for s, _ in runs[L][a]) - min(s for s, _ in runs[L][a]) for a in ARMS)
        stats[L] = (med, spread)
        out.append(f"{L}: prefill base {med['base']:.3f} s, cand {med['cand']:.3f} s ({B.pct(med['cand'], med['base'])}), "
                   f"kv8 mode {med['h']:.3f} s ({B.pct(med['h'], med['base'])}); spread {spread:.3f} s")
    out.append(f"tokens equal across rounds in every arm: {tok_arm}")
    if (ident[("f16", "default")][1] or ident[("kv8", "default")][1] or ident[("f16", "h")][1]
            or not st_ok or not t45_ok or not tok_arm or not kl_ok):
        v = "FAIL"
    else:
        keep = (all(stats[L][0]["base"] - stats[L][0]["h"] >= GAIN_LONG * stats[L][0]["base"] for L in LONG)
                and all(stats[L][0]["h"] <= stats[L][0]["base"] + stats[L][1] for L in LENGTHS if L not in LONG)
                and all(stats[L][0]["cand"] <= stats[L][0]["base"] + stats[L][1] for L in LENGTHS))
        v = "KEEP" if keep else "NO_BENEFIT"
    out.append(f"{LABEL} verdict: {v}")
    print("\n".join(out))
    return 0 if v in ("KEEP", "NO_BENEFIT") else 1


if __name__ == "__main__":
    sys.exit(verdict(sys.argv[1]))
