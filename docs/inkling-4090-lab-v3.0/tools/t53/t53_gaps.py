#!/usr/bin/env python3
"""Kernel-boundary gap histogram of the decode steps (T53 (5), input to K23).
usage: t53_gaps.py <nsys sqlite export> [--json OUT]

Same step definition as t16/t16_kernels.py: decode starts after the last prefill kernel, the first two
steps are dropped, steps are counted by the 48 split-attention kernels. A gap is
start[i+1] - end[i] (clamped at 0) between consecutive kernels in start order on one stream; pairs are
grouped by (kernel A -> kernel B). The upper bound of fusing a pair is the gap it would remove
(no PDL on sm_89, so a fused kernel removes the boundary but adds nothing else here).
Negative gaps (overlap) are counted separately and are 0 in the totals.
"""
import argparse, collections, json, sqlite3, sys

PREFILL = ("astral_ink_attn_prefill", "astral_ink_attn_prefill_kv8")
STEP = "astral_ink_attn_split"
BUCKETS = (0.25, 0.5, 1.0, 2.0, 4.0)   # upper edges in us, last bucket is open


def load(path):
    db = sqlite3.connect(path)
    return db.execute("SELECT s.value, k.start, k.end, k.streamId FROM CUPTI_ACTIVITY_KIND_KERNEL k "
                      "JOIN StringIds s ON k.shortName = s.id ORDER BY k.start").fetchall()


def decode_rows(rows):
    last_pf = max((i for i, r in enumerate(rows) if r[0] in PREFILL), default=-1)
    dec = rows[last_pf + 1:]
    steps = sum(r[0].startswith(STEP) for r in dec) / 48
    if steps < 3:
        raise SystemExit("too few decode steps: %.1f" % steps)
    dec = dec[int(2 * len(dec) / steps):]
    steps = sum(r[0].startswith(STEP) for r in dec) / 48
    return dec, steps


def gaps(dec):
    """[(A, B, gap_us, overlapped)] for consecutive kernels on the same stream, plus a histogram of gap sizes."""
    last = {}
    out, hist = [], collections.Counter()
    for name, start, end, stream in dec:
        if stream in last:
            pn, pend = last[stream]
            g = (start - pend) / 1e3
            out.append((pn, name, max(0.0, g), g < 0))
            hist[next((i for i, e in enumerate(BUCKETS) if max(0.0, g) <= e), len(BUCKETS))] += 1
        last[stream] = (name, end)
    return out, hist


def summarize(dec, steps):
    g, hist = gaps(dec)
    total = sum(x[2] for x in g) / steps
    busy = sum(e - s for _, s, e, _ in dec) / steps / 1e3
    span = (dec[-1][2] - dec[0][1]) / steps / 1e3
    by = collections.defaultdict(lambda: [0, 0.0])
    for a, b, us, _ in g:
        by[(a, b)][0] += 1
        by[(a, b)][1] += us
    pairs = [{"a": a, "b": b, "per_step": n / steps, "us_per_step": t / steps, "mean_us": t / n} for (a, b), (n, t) in by.items()]
    pairs.sort(key=lambda p: -p["us_per_step"])
    return {"steps": steps, "busy_us": busy, "span_us": span, "gap_us": total, "overlapped_pairs": sum(x[3] for x in g) / steps,
            "gap_share_of_span": total / span, "hist": {("<=%g" % BUCKETS[i]) if i < len(BUCKETS) else ">%g" % BUCKETS[-1]: n / steps
                                                     for i, n in sorted(hist.items())},
            "boundaries_per_step": len(g) / steps, "pairs": pairs}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("sqlite"); ap.add_argument("--json"); ap.add_argument("--top", type=int, default=25)
    a = ap.parse_args(argv)
    dec, steps = decode_rows(load(a.sqlite))
    s = summarize(dec, steps)
    print("steps %.1f  busy %.1f us  span %.1f us  gaps %.1f us/step (%.1f%% of span)  boundaries %.1f/step  overlapped %.1f/step"
          % (s["steps"], s["busy_us"], s["span_us"], s["gap_us"], 100 * s["gap_share_of_span"], s["boundaries_per_step"], s["overlapped_pairs"]))
    print("histogram per step:", {k: round(v, 1) for k, v in s["hist"].items()})
    print("upper bound us/step if this boundary disappeared (largest first):")
    for p in s["pairs"][:a.top]:
        print("%7.1f us  %5.1f/step  mean %.2f  %s -> %s" % (p["us_per_step"], p["per_step"], p["mean_us"], p["a"], p["b"]))
    if a.json:
        with open(a.json, "w") as f:
            json.dump(s, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
