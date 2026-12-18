#!/usr/bin/env python3
"""QSA block recall between two kept-block dumps (qwen4-gpu --dump-layers ... --kept-only; Q4-17, v3.0.236).

Usage: q4_kept_recall.py <ref prefix> <test prefix> <layers a,b,..> [--stride s] [--from p]

Reads <prefix>.L<l>.kept.u32 (per token: count, then the kept blocks ascending, u32 LE). Positions p >= --from (default
2048: below it every block is kept, (p + 1) / c <= budget / c) taken every --stride (default 1) positions. Per layer:
mean and 1st percentile of recall |ref & test| / |ref|, the share of positions with identical sets, and the
positions compared; plus the minimum layer mean. Needs numpy.
"""
import json
import sys

import numpy as np


def load(path):
    a = np.fromfile(path, dtype="<u4")
    offs, i = [], 0
    while i < a.size:
        n = int(a[i])
        offs.append((i + 1, n))
        i += 1 + n
    if i != a.size:
        raise SystemExit("%s: truncated" % path)
    return a, offs


def recall(ref, test, start, stride):
    (ra, ro), (ta, to) = ref, test
    if len(ro) != len(to):
        raise SystemExit("token counts differ: %d vs %d" % (len(ro), len(to)))
    rec, same = [], 0
    for p in range(start, len(ro), stride):
        (i, n), (j, m) = ro[p], to[p]
        r, t = ra[i:i + n], ta[j:j + m]
        k = np.intersect1d(r, t, assume_unique=True).size
        rec.append(k / n if n else 1.0)
        same += int(n == m and k == n)
    rec = np.array(rec)
    return {"positions": int(rec.size), "mean": float(rec.mean()) if rec.size else None,
            "p01": float(np.percentile(rec, 1)) if rec.size else None, "identical_share": same / rec.size if rec.size else None}


def main(argv):
    if len(argv) < 3:
        raise SystemExit(__doc__)
    stride, start, rest = 1, 2048, argv[3:]
    while rest:
        if rest[0] == "--stride":
            stride = int(rest[1])
        elif rest[0] == "--from":
            start = int(rest[1])
        else:
            raise SystemExit("unknown argument " + rest[0])
        rest = rest[2:]
    out = {"stride": stride, "from": start, "layers": {}}
    for l in argv[2].split(","):
        out["layers"][l] = recall(load("%s.L%s.kept.u32" % (argv[0], l)), load("%s.L%s.kept.u32" % (argv[1], l)), start, stride)
    means = [v["mean"] for v in out["layers"].values() if v["mean"] is not None]
    out["min_layer_mean"] = min(means) if means else None
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
