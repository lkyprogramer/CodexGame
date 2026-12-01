#!/usr/bin/env python3
"""T62 step 0 (CPU): which DFlash2 context-import chunks of a cold prefill can be skipped.

Models crates/model/src/dflash2.rs (ring sizing, store_ctx per chunk) and dspark.cu (reader):
  L = min(pos + nblk, capacity); lo(t) = max(0, L - (W + nblk - 1) + t), t in [0, nblk)
  ring rows = max(W + nblk, tmax) unless that is >= capacity (then plain rows, one per position)
A position is represented by the last write that reached its ring row. The skip rule is checked
by simulating the ring, so it fails if a read row holds a stale or missing position.
"""
import sys

def ring_rows(W, nblk, tmax, capacity):
    r = max(W + nblk, tmax)
    return (r, True) if r < capacity else (capacity, False)

def reader_rows(P, W, nblk, capacity):
    """First round after a prefill of P tokens: the reader's own keys, per block row t."""
    L = min(P + nblk, capacity)
    win = W + nblk - 1
    return [(max(0, L - win + t), L) for t in range(nblk)]

def first_row_read(P, W, nblk, capacity):
    return max(0, min(lo for lo, _ in reader_rows(P, W, nblk, capacity)))

def skipped_chunks(P, W, nblk, chunk, capacity):
    """Conservative: skip chunks whose end is <= first_row_read - 1 (one spare row)."""
    a = first_row_read(P, W, nblk, capacity)
    end = max(0, a - 1)
    n = 0
    while (n + 1) * chunk <= min(end, P):
        n += 1
    return n

def check(P, W, nblk, chunk, capacity, tmax, skip):
    """True if the first round reads only present, current rows when the first 'skip' chunks are dropped."""
    rows, is_ring = ring_rows(W, nblk, tmax, capacity)
    owner = {}
    c = 0
    # writes after the skipped chunks, in order; only the last 'rows' positions can survive in a ring
    start = skip * chunk
    for p in range(max(start, P - rows) if is_ring else start, P):
        owner[p % rows if is_ring else p] = p
    for p in range(P, P + nblk):  # the block's own keys
        if p < capacity:
            owner[p % rows if is_ring else p] = p
    for lo, L in reader_rows(P, W, nblk, capacity):
        for key in range(lo, L):
            slot = key % rows if is_ring else key
            if owner.get(slot) != key:
                return False
    return True

def simulate(segments, W, nblk, capacity, tmax, extra=0, dirty=True):
    """Prefill 'segments' of chunk sizes in order (several calls = incremental prefill), then one
    draft round after each call. Returns False if a round reads a missing or stale row.
    dirty: the ring starts full of rows of an earlier request (Session::reset does not clear it).
    extra: skip this many rows more than the rule allows (negative control)."""
    rows, is_ring = ring_rows(W, nblk, tmax, capacity)
    slot = lambda p: p % rows if is_ring else p
    owner = {r: "old" for r in range(rows)} if dirty else {}
    pos = 0
    for sizes in segments:
        P = pos + sum(sizes)
        limit = max(0, first_row_read(P, W, nblk, capacity) - 1) + extra
        for t in sizes:
            if not pos + t <= limit:  # whole chunk below the limit is skipped
                for p in range(pos, pos + t):
                    owner[slot(p)] = p
            pos += t
        # the first round after this call; the block's own keys are written by the draft itself
        seen = dict(owner)
        for p in range(pos, min(pos + nblk, capacity)):
            seen[slot(p)] = p
        for lo, L in reader_rows(pos, W, nblk, capacity):
            if any(seen.get(slot(k)) != k for k in range(lo, L)):
                return False
    return True

def stress():
    """Dirty ring, incremental prefill, halved and tiny chunks."""
    plans = [[[2048] * 6], [[2047, 1] * 4], [[1] * 40 + [2048] * 5], [[1024] * 9 + [512, 256, 1]],
             [[2048] * 3, [300], [2048, 2048, 7], [1]], [[4096 // 2] * 2, [1] * 5, [2048] * 4],
             [[5], [2048] * 5, [2, 1, 1]], [[1024] * 7, [1024, 512]]]
    n = bad = neg = neg_caught = 0
    for W in (16, 128, 2048):
        for nblk in (1, 4, 8):
            for segs in plans:
                cap = sum(map(sum, segs)) + 64
                n += 1
                bad += not simulate(segs, W, nblk, cap, 2048)
                # negative control: skip a row past the rule, only meaningful if it removes a read row
                total = cap - 64
                if total > W + 2048 + 1:
                    neg += 1
                    neg_caught += not simulate(segs, W, nblk, cap, 2048, extra=W + 2048)
    return n, bad, neg, neg_caught

def tight():
    """One-row control on 1-row chunks: the rule plus its spare row still passes, one row more fails."""
    n = ok = caught = 0
    for W in (16, 128, 2048):
        for nblk in (1, 4, 8):
            segs = [[1] * (W + nblk + 200)]
            cap = len(segs[0]) + 64
            n += 1
            ok += simulate(segs, W, nblk, cap, 2048, extra=1)
            caught += not simulate(segs, W, nblk, cap, 2048, extra=2)
    return n, ok, caught

def main():
    W_list, B_list = (4, 16, 128, 2048), (1, 4, 8)
    n = bad = 0
    for W in W_list:
        for B in B_list:
            for P0 in (0, 1, W - 1, W, W + 1, 2 * W, 2 * W + 1, 204800):
                for d in (1, B, B + 8):
                    for chunk in (2048,):
                        P = P0
                        cap = P + d
                        if cap < B or P < 0:
                            continue
                        s = skipped_chunks(P, W, B, chunk, cap)
                        n += 1
                        if not check(P, W, B, chunk, cap, chunk, s):
                            bad += 1
                            print("BAD", W, B, P, cap, s)
    # negative controls must fail: one chunk too many, and the naive rule 'skip everything below P - W'
    neg_total = neg_caught = 0
    for W in (128, 2048):
        for B in (1, 8):
            for P in (2 * W + 1, 204800):
                cap = P + B
                s = skipped_chunks(P, W, B, 2048, cap)
                if s * 2048 + 2048 <= P:
                    neg_total += 1
                    neg_caught += not check(P, W, B, 2048, cap, 2048, s + 1)
    # real configuration (nblk 8, W 2048, 200K)
    s = skipped_chunks(204800, 2048, 8, 2048, 204800 + 2048)
    print("cases", n, "bad", bad, "| negative control: one extra chunk caught", neg_caught, "/", neg_total)
    print("P=204800 W=2048 B=8 chunk=2048: skip", s, "of", 204800 // 2048)
    sn, sbad, sneg, scaught = stress()
    print("stress (dirty ring, incremental prefill, odd chunks): cases", sn, "bad", sbad, "| over-skip caught", scaught, "/", sneg)
    return 1 if bad or neg_caught != neg_total or sbad or scaught != sneg else 0

if __name__ == "__main__":
    sys.exit(main())
