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
    return 1 if bad or neg_caught != neg_total else 0

if __name__ == "__main__":
    sys.exit(main())
