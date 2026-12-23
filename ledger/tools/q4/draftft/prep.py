#!/usr/bin/env python3
"""Joins the server's records (ASTRAL_Q4_DISTILL) with the runner's lines into what train.py reads.

usage: prep.py <records.bin> <run.jsonl> <out dir>
A context row belongs to the token at its position and all before it: rows are found again by a hash of that prefix, so a request finds the rows
that earlier requests of its session computed. Written: seq.npy (tokens of all requests), req.npy (begin, prompt, length, session, held out,
begin in ctx, begin in dist), ctx.npy (per request, the byte offset of the row of each position from max(0, prompt - 2056), -1 when missing),
did.npy / dpr.npy (the target's distribution of each generated token, 20 wide, -1 / 0 when missing).
"""
import json, mmap, os, sys
import numpy as np

src, runs, out = sys.argv[1:4]
H, K, BACK = 2048, 20, 2056
os.makedirs(out, exist_ok=True)
f = open(src, "rb")
m = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
size = len(m)
rng = np.random.default_rng(1)
R = rng.integers(1, 2**63, 400000, dtype=np.uint64) | np.uint64(1)
T = rng.integers(1, 2**63, 250000, dtype=np.uint64)
lines = [json.loads(l) for l in open(runs)]
lines = [x for x in lines if x["status"] == 200]
reqs, rows, dist, at = [], [], [], 0
while at + 12 <= size:
    k, a, b = np.frombuffer(m, np.uint32, 3, at).tolist()
    at += 12
    if k == 2:
        n = 2 * H * b
        rows.append((a, b, at))
    elif k == 3:
        n = 8 * b
        dist.append((a, b, at))
    elif k == 4:
        n = 4 * (a + b)
    else:
        raise SystemExit(f"record kind {k} at {at}")
    if at + n > size:
        break
    if k == 4:
        reqs.append((np.frombuffer(m, np.uint32, a + b, at).copy(), a, rows, dist))
        rows, dist = [], []
    at += n
print("requests", len(reqs), "runner lines", len(lines))
# The server may have ended a request the runner did not count (an error reply): each line takes the next request of its prompt's length.
j, of = 0, []
for x in lines:
    k = next((k for k in range(j, min(j + 5, len(reqs))) if reqs[k][1] == x["in"]), None)
    if k is not None:
        of.append((k, x))
        j = k + 1
print("lines without a request", len(lines) - len(of))
of = dict(of)
lines = [of.get(k) for k in range(len(reqs))]
n = len(reqs)
bad = [i for i in range(n) if lines[i] and abs(lines[i]["out"] - (len(reqs[i][0]) - reqs[i][1])) > 1]
print("other lengths", len(bad))
keys, offs, pre = [], [], []
for s, p, rw, _ in reqs[:n]:
    with np.errstate(over="ignore"):
        h = np.cumsum(R[: len(s)] * T[s], dtype=np.uint64)
    pre.append(h)
    for a, b, o in rw:
        b = min(b, len(s) - a)
        if b > 0:
            keys.append(h[a : a + b])
            offs.append(o + 2 * H * np.arange(b, dtype=np.int64))
keys, offs = np.concatenate(keys), np.concatenate(offs)
o = np.argsort(keys, kind="stable")
keys, offs = keys[o], offs[o]
print("rows", len(keys), "GB", len(keys) * 2 * H / 1e9)
req, ctx, did, dpr, seq = [], [], [], [], []
bs = bc = bd = miss = 0
for i, (s, p, _, ds) in enumerate(reqs[:n]):
    if lines[i] is None:
        continue
    lo = max(0, p - BACK)
    h = pre[i][lo:]
    j = np.searchsorted(keys, h)
    j[j == len(keys)] = 0
    c = np.where(keys[j] == h, offs[j], -1)
    miss += int((c[: max(0, len(s) - 9 - lo)] < 0).sum())
    g = len(s) - p
    di, dp = np.full((g, K), -1, np.int32), np.zeros((g, K), np.float32)
    for a, b, at in ds:
        if p <= a < len(s):
            v = np.frombuffer(m, np.uint32, 2 * b, at)
            b = min(b, K)
            di[a - p, :b], dp[a - p, :b] = v[0 : 2 * b : 2].astype(np.int32), v[1 : 2 * b : 2].copy().view(np.float32)
    req.append((bs, p, len(s), lines[i]["s"], int(lines[i]["hold"]), bc, bd))
    seq.append(s.astype(np.int32)), ctx.append(c), did.append(di), dpr.append(dp)
    bs, bc, bd = bs + len(s), bc + len(c), bd + g
np.save(out + "/seq.npy", np.concatenate(seq)), np.save(out + "/req.npy", np.array(req, np.int64)), np.save(out + "/ctx.npy", np.concatenate(ctx))
np.save(out + "/did.npy", np.concatenate(did)), np.save(out + "/dpr.npy", np.concatenate(dpr))
has = np.concatenate(did)[:, 0] >= 0
print("generated", bd, "with a distribution %.4f" % has.mean(), "context rows missing", miss, "of", bc, "held-out requests", sum(r[4] for r in req))
