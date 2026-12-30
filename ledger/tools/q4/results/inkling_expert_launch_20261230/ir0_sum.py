#!/usr/bin/env python3
"""IR0: share and rate of the NVFP4 expert kernel in the verify rounds, from the nsys trace of the shipped engine and the recorded items."""
import sqlite3, struct, sys, collections
O = "runs/q4/conc/ir0"
G = {"gu": 2304 * 2304 * .5625, "dn": 2304 * 1152 * .5625}
for n in (6000, 60000):
    c = sqlite3.connect(f"{O}/nsys{n}.sqlite")
    names = dict(c.execute("select id, value from StringIds"))
    K = [(a, b, names[s], gy, gx, bx) for a, b, s, gy, gx, bx in c.execute("select start,end,shortName,gridY,gridX,blockX from CUPTI_ACTIVITY_KIND_KERNEL order by start")]
    # rounds: from one spec accept kernel to the next
    acc = [i for i, k in enumerate(K) if "accept" in k[2]]
    print(n, "kernels", len(K), "accept kernels", len(acc), {k for k in {x[2] for x in K} if "accept" in k})
    lo, hi = acc[0], acc[-1]
    R = K[lo + 1:hi + 1]
    span = R[-1][1] - R[0][0]
    busy = collections.Counter(); cnt = collections.Counter()
    for a, b, s, *_ in R: busy[s] += b - a; cnt[s] += 1
    tot = sum(busy.values())
    print("  rounds %d span %.3f ms a round, busy %.3f" % (len(acc) - 1, span / 1e6 / (len(acc) - 1), tot / 1e6 / (len(acc) - 1)))
    for s, v in busy.most_common(12): print("    %-34s %5.1f %% of busy  %4d a round  %.2f us" % (s, 100 * v / tot, cnt[s] / (len(acc) - 1), v / cnt[s] / 1e3))
    w = open(f"{O}/items{n}.bin", "rb").read(); w = struct.unpack("<%dI" % (len(w) // 4), w)
    at = 0; ex = collections.defaultdict(list)
    while at < len(w):
        rows, mi, ps = w[at + 1:at + 4]; fl = w[at + 4:at + 4 + ps]; at += 4 + ps
        for p in range(ps):
            if fl[p]: ex[rows].append(sum(1 for i in range(mi) if w[at + 18 * i + 1]))
            at += 18 * mi
    it = [k for k in R if "gemm_nvfp4_items" in k[2] and "items1" not in k[2]]
    D = collections.defaultdict(lambda: [[], []])
    for j, k in enumerate(it): D[k[3] // 8][j & 1].append(k[1] - k[0])
    left = {1008: 0., 1067: 0.}
    for T in sorted(D):
        e = sum(ex[T]) / max(1, len(ex[T])); o = []
        for q, nm in enumerate(("gu", "dn")):
            d = D[T][q]; m = sum(d) / len(d); o.append("%s %d launches %.1f us %.0f GB/s" % (nm, len(d), m / 1e3, e * G[nm] / m))
            for C in left: left[C] += sum(d) - len(d) * e * G[nm] / C
        print("  rows %d: %.1f experts;" % (T, e), "; ".join(o))
    s = sum(k[1] - k[0] for k in it)
    print("  S = %.1f %% of busy, %.1f %% of the span; time above the floor at 1008 GB/s %.1f %%, at 1067 GB/s %.1f %% of the span" % (100 * s / tot, 100 * s / span, *(100 * left[C] / span for C in left)))