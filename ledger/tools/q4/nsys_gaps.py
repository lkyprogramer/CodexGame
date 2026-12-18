#!/usr/bin/env python3
"""GPU idle time of an nsys export (sqlite): where the device waits on the host.

usage: nsys_gaps.py <profile.sqlite> [min_gap_us] [first kernel]

Merges kernels, memcpys and memsets into busy intervals, then reports the span from the first to the last of them,
the busy time, the idle time, the gaps of at least min_gap_us (default 200) with their count, sum and largest, the
host-to-device copies, and the CUDA API calls that took the most time. With a kernel name (a substring), the window
starts at that kernel's first launch, which leaves the weight upload out. M4-E step 0 (v3.0.249): the gaps between
prefill launches are the host's upload and launch work, which runs while the device waits.
"""
import sqlite3
import sys


def main():
    db = sys.argv[1]
    min_gap = float(sys.argv[2]) if len(sys.argv) > 2 else 200.0
    c = sqlite3.connect(db)
    names = {r[0]: r[1] for r in c.execute('select id, value from StringIds')}
    t0 = 0
    if len(sys.argv) > 3:
        ks = [s for s, n in c.execute('select start, shortName from CUPTI_ACTIVITY_KIND_KERNEL') if sys.argv[3] in names.get(n, '')]
        if not ks:
            print('no kernel named like %s' % sys.argv[3])
            return
        t0 = min(ks)
        print('window from the first %s' % sys.argv[3])
    iv = [(s, e) for s, e in c.execute('select start, end from CUPTI_ACTIVITY_KIND_KERNEL where start >= ?', (t0,))]
    iv += [(s, e) for s, e in c.execute('select start, end from CUPTI_ACTIVITY_KIND_MEMCPY where start >= ?', (t0,))]
    iv += [(s, e) for s, e in c.execute('select start, end from CUPTI_ACTIVITY_KIND_MEMSET where start >= ?', (t0,))]
    iv.sort()
    if not iv:
        print('no device activity')
        return
    busy = 0
    gaps = []
    cs, ce = iv[0]
    for s, e in iv[1:]:
        if s > ce:
            busy += ce - cs
            gaps.append((s - ce, ce))
            cs, ce = s, e
        else:
            ce = max(ce, e)
    busy += ce - cs
    span = ce - iv[0][0]
    big = sorted((g for g in gaps if g[0] >= min_gap * 1e3), reverse=True)
    print('span %.3f s, busy %.3f s, idle %.3f s (%.1f%%)' % (span / 1e9, busy / 1e9, (span - busy) / 1e9,
                                                         100.0 * (span - busy) / span))
    print('gaps >= %.0f us: %d, sum %.3f s, largest %s ms' % (min_gap, len(big), sum(g for g, _ in big) / 1e9,
                                                            ', '.join('%.2f' % (g / 1e6) for g, _ in big[:8])))
    for lo, hi in ((0, 10), (10, 100), (100, 1000), (1000, 10000), (10000, 1e12)):
        sel = [g for g, _ in gaps if lo * 1e3 <= g < hi * 1e3]
        print('  gaps %g-%g us: %d, sum %.3f s' % (lo, hi, len(sel), sum(sel) / 1e9))
    h2d = list(c.execute('select count(*), sum(bytes), sum(end - start) from CUPTI_ACTIVITY_KIND_MEMCPY where copyKind = 1 and start >= ?', (t0,)))
    d2h = list(c.execute('select count(*), sum(bytes), sum(end - start) from CUPTI_ACTIVITY_KIND_MEMCPY where copyKind = 2 and start >= ?', (t0,)))
    for tag, (n, b, t) in (('H2D', h2d[0]), ('D2H', d2h[0])):
        print('%s copies %d, %.1f MB, device time %.3f s' % (tag, n or 0, (b or 0) / 1e6, (t or 0) / 1e9))
    api = {}
    for nid, s, e in c.execute('select nameId, start, end from CUPTI_ACTIVITY_KIND_RUNTIME where start >= ?', (t0,)):
        n = names.get(nid, str(nid))
        a = api.setdefault(n, [0, 0])
        a[0] += 1
        a[1] += e - s
    for n, (k, t) in sorted(api.items(), key=lambda x: -x[1][1])[:8]:
        print('api %-40s n=%-7d %.3f s' % (n[:40], k, t / 1e9))


if __name__ == '__main__':
    main()
