"""M1 mechanism task: k-hop successor on a single random cycle, renamed every sequence.

Hop encoding: "token" = one token HOP0 + k (k = 5, 6 never occur in training, so their OOD scores test the
untrained token, not longer chains); "unary" = six slots, k STEP tokens then PAD, and the last slot and the read-out
position are PAD in all training data, so k = 5, 6 test unseen slot positions; "vlen" = SEP start, k STEP tokens, ANS,
answer, PAD (read-out at ANS: an OOD length is a longer STEP run, with no token that training did not see).

tokens: BOS, then N shuffled (src, dst) pairs, the same pairs again in a new order, then Q queries
SEP start hop answer. The second listing's dst tokens are predictable one-hop look-ups and are
trained too (induction signal); accuracy is measured on the query answers only. Node names are fresh
per sequence; every length k has the same N - k edges off its path; train / dev / test draw from
disjoint seed ranges (hashed).
"""
import hashlib

import torch

from m1_model import ANS, BOS, HOP0, PAD, SEP

N, Q, ENC = 32, 16, "token"
HOPS = 6                                             # slots of the unary encoding
LEN = 1 + 4 * N + 4 * Q
TRAIN_K = (1, 2, 3, 4)
OOD_K = (5, 6)
SPLITS = ("train", "dev", "test")


def setup(n, q, enc="token"):
    """Another graph size or hop encoding (before any batch)."""
    global N, Q, ENC, LEN
    assert 12 < n <= 256 and q <= n and enc in ("token", "unary", "vlen")
    N, Q, ENC = n, q, enc
    LEN = 1 + 4 * n + q * (3 + width())


def width():
    """Slots between the start token and the answer (vlen: the widest case, ANS included)."""
    return {"token": 1, "unary": HOPS, "vlen": HOPS + 1}[ENC]


def curriculum(step, steps):
    """Hop lengths in use at this step: k joins the mix after (k - 1) tenths of the run."""
    return tuple(k for k in TRAIN_K if step >= (k - 1) * steps // 10)


def batch(split, seed, step, size, device, ks=TRAIN_K, meta=False):
    assert split in SPLITS
    h = hashlib.sha256(("%s/%d/%d" % (split, seed, step)).encode()).digest()  # CPU generators keep only 32 seed bits
    g = torch.Generator(device=device).manual_seed(int.from_bytes(h[:8], "big") >> 1)
    r = lambda n: torch.rand(size, n, device=device, generator=g)
    names = r(256).argsort(1)[:, :N]                # cycle position -> node name (byte)
    lists = [r(N).argsort(1) for _ in range(2)]
    start = r(N).argsort(1)[:, :Q]
    k = torch.tensor(ks, device=device)[torch.randint(len(ks), (size, Q), device=device, generator=g)]
    ans = names.gather(1, (start + k) % N)
    ids = torch.empty(size, LEN, dtype=torch.long, device=device)
    ids[:, 0] = BOS
    for i, e in enumerate(lists):
        o = 1 + 2 * N * i
        ids[:, o:o + 2 * N:2], ids[:, o + 1:o + 2 * N:2] = names.gather(1, e), names.gather(1, (e + 1) % N)
    q, h = 1 + 4 * N, width()
    b = torch.arange(q, LEN, 3 + h, device=device)
    ids[:, b], ids[:, b + 1] = SEP, names.gather(1, start)
    if ENC == "vlen":                                                     # SEP start STEP*k ANS ans PAD...
        ids[:, q:] = PAD
        ids[:, b], ids[:, b + 1] = SEP, names.gather(1, start)
        for j in range(HOPS):
            ids[:, b + 2 + j] = torch.where(k > j, HOP0, PAD)
        row = torch.arange(size, device=device)[:, None]
        ids[row, b + 2 + k] = ANS
        ids[row, b + 3 + k] = ans
        pos = b + 2 + k                                                   # ANS predicts the answer (position per sample)
    else:
        for j in range(h):
            ids[:, b + 2 + j] = k + HOP0 if h == 1 else torch.where(k > j, HOP0, PAD)
        ids[:, b + 2 + h] = ans
        pos = b + 1 + h                                                   # the last hop token predicts the answer
    look = torch.arange(1 + 2 * N, 1 + 4 * N, 2, device=device)           # src tokens of the second listing predict dst
    return (ids, pos, look, k, ans, names, start) if meta else (ids, pos, look, k, ans)
