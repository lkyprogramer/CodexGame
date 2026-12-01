"""K24 timing summary: python3 -I k24_sum.py results/time.txt. Stdlib only."""
import collections, re, statistics as st, sys
D = collections.defaultdict(list)
for line in open(sys.argv[1]):
    m = re.match(r"\d+ (off|on) (\d+) rc=(\d+) prompt \d+ tok in ([\d.]+) s marker=(\d+) tok=(\w+)", line)
    if not m or m[3] != "0":
        raise SystemExit("bad line: " + line)
    D[(int(m[2]), m[1])].append((float(m[4]), m[5], m[6]))
for L in sorted({k[0] for k in D}):
    off, on = D[(L, "off")], D[(L, "on")]
    toks = {x[2] for x in off + on}
    mo, mn = st.median([x[0] for x in off]), st.median([x[0] for x in on])
    spread = max(max(x[0] for x in off) - min(x[0] for x in off), max(x[0] for x in on) - min(x[0] for x in on))
    print(f"{L}: prefill median {mo:.3f} -> {mn:.3f} s, gain {mo - mn:+.3f} s ({100 * (mo - mn) / mo:+.2f}%) vs larger spread {spread:.3f} s -> {'beyond' if mo - mn > spread else 'within'} noise; tokens equal {len(toks) == 1}; on markers {sorted({x[1] for x in on})}")
