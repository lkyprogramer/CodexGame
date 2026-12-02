"""K24 timing summary: python3 -I k24_sum.py results/time.txt. Stdlib only.

Fail-closed (v3.0.74, after an outside review): the input must hold exactly the frozen matrix of
k24.sh -- lengths 32768 / 130944 / 200704, arms off / on, rounds 1 / 2 / 3, one line each, rc 0,
marker 0 off and 1 on, one token hash per length. Anything else exits 2 before any verdict.
Exit 0 with KEEP only if every length's gain exceeds its larger arm spread; exit 1 otherwise.
"""
import collections, re, statistics as st, sys


def die(msg):
    print(msg, file=sys.stderr)
    sys.exit(2)


LENGTHS, ARMS, ROUNDS = (32768, 130944, 200704), ("off", "on"), (1, 2, 3)
D = collections.defaultdict(list)
seen = set()
for line in open(sys.argv[1]):
    m = re.fullmatch(r"(\d+) (off|on) (\d+) rc=(\d+) prompt (\d+) tok in ([\d.]+) s marker=(\d+) tok=(\w+)\n?", line)
    if not m or m[4] != "0":
        die("bad line: " + line)
    key = (int(m[3]), m[2], int(m[1]))
    if key in seen:
        die(f"duplicate cell {key}")
    seen.add(key)
    if int(m[5]) != int(m[3]):
        die(f"prompt length {m[5]} != {m[3]}")
    if m[7] != ("1" if m[2] == "on" else "0"):
        die(f"marker {m[7]} wrong for {key}")
    D[(int(m[3]), m[2])].append((float(m[6]), m[8]))
want = {(L, a, r) for L in LENGTHS for a in ARMS for r in ROUNDS}
if seen != want:
    die(f"matrix incomplete or extra: missing {sorted(want - seen)}, extra {sorted(seen - want)}")
keep = True
for L in LENGTHS:
    off, on = D[(L, "off")], D[(L, "on")]
    toks = {x[1] for x in off + on}
    if len(toks) != 1:
        die(f"{L}: token hashes differ {sorted(toks)}")
    mo, mn = st.median([x[0] for x in off]), st.median([x[0] for x in on])
    spread = max(max(x[0] for x in xs) - min(x[0] for x in xs) for xs in (off, on))
    beyond = mo - mn > spread
    keep &= beyond
    print(f"{L}: prefill median {mo:.3f} -> {mn:.3f} s, gain {mo - mn:+.3f} s ({100 * (mo - mn) / mo:+.2f}%) vs larger spread {spread:.3f} s -> {'beyond' if beyond else 'within'} noise; tokens equal True")
print("time gate:", "KEEP" if keep else "NO_BENEFIT")
sys.exit(0 if keep else 1)
