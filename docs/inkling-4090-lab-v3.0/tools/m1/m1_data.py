"""M1 mechanism task: k-hop successor on a single random cycle, renamed every sequence.

tokens: BOS, then N shuffled (src, dst) pairs, the same pairs again in a new order, then Q queries
SEP start hop answer. The second listing's dst tokens are predictable one-hop look-ups and are
trained too (induction signal); accuracy is measured on the query answers only. Node names are fresh
per sequence; every length k has the same N - k edges off its path; train / dev / test draw from
disjoint seed ranges (hashed).
"""
import hashlib

import torch

from m1_model import BOS, HOP0, SEP

N, Q = 32, 16
LEN = 1 + 4 * N + 4 * Q
TRAIN_K = (1, 2, 3, 4)
OOD_K = (5, 6)
SPLITS = ("train", "dev", "test")


def batch(split, seed, step, size, device, ks=TRAIN_K):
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
    q = 1 + 4 * N
    ids[:, q::4], ids[:, q + 1::4], ids[:, q + 2::4], ids[:, q + 3::4] = SEP, names.gather(1, start), k + HOP0, ans
    pos = torch.arange(q + 2, LEN, 4, device=device)                      # the hop token predicts the answer
    look = torch.arange(1 + 2 * N, 1 + 4 * N, 2, device=device)           # src tokens of the second listing predict dst
    return ids, pos, look, k, ans
