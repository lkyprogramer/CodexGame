"""Q4-10a diagnosis (v3.0.192): where the --tmax 1 arm departs from the base launch size, token by token.
usage: python -I q4_10a_diag.py <Q4-10a dir> <arm> <base> <layers, comma-separated>
Files as in q4_10a_cmp.py (rows of 4 * 2048 f32; kept blocks per token for QSA layers).  Per layer, for the layer
input, the layer output and the layer update (out - in): the per-token relative difference |a - b| / |b| of the arm
a against the base b; the first token above 1e-7, 1e-5, 1e-3, 1e-1; the median and the largest value per 512-token
segment.  For QSA layers also the tokens whose kept blocks differ, per segment.  Writes diag.json into the
directory and prints one line per layer and kind.  Report only: no gate.
"""
import json, os, sys

import numpy as np

D, ARM, BASE, LAYERS = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), [int(x) for x in sys.argv[4].split(",")]
SH, SEG, MARKS = 4 * 2048, 512, (1e-7, 1e-5, 1e-3, 1e-1)


def load(t, l, e):
    return np.fromfile(os.path.join(D, "t%d.L%d.%s" % (t, l, e)), dtype="<f4").reshape(-1, SH).astype(np.float64)


def kept(t, l):
    p = os.path.join(D, "t%d.L%d.kept.u32" % (t, l))
    if not os.path.exists(p):
        return None
    a = np.fromfile(p, dtype="<u4").tolist()
    out, i = [], 0
    while i < len(a):
        n = a[i]
        out.append(frozenset(a[i + 1:i + 1 + n]))
        i += 1 + n
    return out


def profile(a, b):
    den = np.linalg.norm(b, axis=1)
    rel = np.linalg.norm(a - b, axis=1) / np.where(den > 0, den, 1.0)
    first = {"%g" % m: (int(np.argmax(rel > m)) if bool((rel > m).any()) else None) for m in MARKS}
    segs = [{"from": s, "median": float(np.median(rel[s:s + SEG])), "max": float(rel[s:s + SEG].max())} for s in range(0, len(rel), SEG)]
    return {"first_above": first, "max": float(rel.max()), "argmax": int(rel.argmax()), "segments": segs}


res = {"arm": ARM, "base": BASE, "layers": {}}
for l in LAYERS:
    ai, ao, bi, bo = load(ARM, l, "in.f32"), load(ARM, l, "out.f32"), load(BASE, l, "in.f32"), load(BASE, l, "out.f32")
    row = {"in": profile(ai, bi), "out": profile(ao, bo), "update": profile(ao - ai, bo - bi)}
    del ai, ao, bi, bo
    ka, kb = kept(ARM, l), kept(BASE, l)
    if ka is not None and kb is not None:
        diff = np.array([x != y for x, y in zip(ka, kb)])
        row["kept_diff_tokens"] = int(diff.sum())
        row["kept_first_diff"] = int(np.argmax(diff)) if diff.any() else None
        row["kept_diff_per_segment"] = [int(diff[s:s + SEG].sum()) for s in range(0, len(diff), SEG)]
    res["layers"][str(l)] = row
    for k in ("in", "out", "update"):
        p = row[k]
        print("L%d %-6s max %.3g at %d first_above %s seg_median %s" % (l, k, p["max"], p["argmax"], p["first_above"], ["%.1e" % s["median"] for s in p["segments"]]))
    if "kept_diff_tokens" in row:
        print("L%d kept differ at %d tokens, first %s, per segment %s" % (l, row["kept_diff_tokens"], row["kept_first_diff"], row["kept_diff_per_segment"]))
with open(os.path.join(D, "diag.json"), "w") as f:
    json.dump(res, f, indent=1)
