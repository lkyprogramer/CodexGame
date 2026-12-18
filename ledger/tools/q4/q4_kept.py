"""Kept-block files of the Qwen4 QSA layers (qwen4-gpu / qwen4-ref --dump-layers): parse and check them.
File: per token, the count n, then n block ids (u32, little-endian). The token at position p sees nb = (p + 1) // C
complete blocks and keeps exactly min(K, nb) of them (qsa_ref.rs: "the top min(budget / c, blocks) blocks are kept"),
each id in [0, nb), none twice. A file is accepted only when it holds exactly the expected number of tokens, all of
them legal, and nothing after the last one. Shared by q4_09b_cmp.py, q4_10a_cmp.py and q4_kept_recheck.py (v3.0.193).
"""
import array, os, sys

C, K = 4, 512
MAX_PROBLEMS = 20


def is_qsa(layer):
    """Qwen4-35B-A3B: full_attention_interval 4, so layers 3, 7, ..., 39 are QSA."""
    return layer % 4 == 3


def load(path, n, c=C, k=K, p0=0):
    """(sets, problems): sets is a list of n frozensets, or None when the file is missing or any check fails."""
    if not os.path.exists(path):
        return None, ["missing " + os.path.basename(path)]
    with open(path, "rb") as f:
        raw = f.read()
    if len(raw) % 4:
        return None, ["%s: %d bytes, not a multiple of 4" % (os.path.basename(path), len(raw))]
    a = array.array("I")
    a.frombytes(raw)
    if sys.byteorder != "little":
        a.byteswap()
    out, probs, i = [], [], 0
    for j in range(n):
        if i >= len(a):
            probs.append("ends after %d of %d tokens" % (j, n))
            break
        cnt = a[i]
        ids = a[i + 1:i + 1 + cnt]
        if len(ids) != cnt:
            probs.append("token %d: count %d runs past the end" % (j, cnt))
            break
        nb = (p0 + j + 1) // c
        want = min(k, nb)
        s = frozenset(ids)
        if cnt != want:
            probs.append("token %d: %d blocks kept, want %d" % (j, cnt, want))
        if len(s) != cnt:
            probs.append("token %d: a block id repeats" % j)
        if cnt and max(ids) >= nb:
            probs.append("token %d: block %d is not visible (%d complete blocks)" % (j, max(ids), nb))
        out.append(s)
        i += 1 + cnt
        if len(probs) >= MAX_PROBLEMS:
            break
    if not probs and i != len(a):
        probs.append("%d values after token %d" % (len(a) - i, n - 1))
    return (None if probs else out), probs


def active(sets, c=C, p0=0):
    """Tokens that keep fewer complete blocks than they can see (selection is doing something)."""
    return sum(1 for j, s in enumerate(sets) if len(s) < (p0 + j + 1) // c)


def compare(a, b, same_min, diff_max):
    """Gate dict for two legal, equally long kept lists: same-set share, largest symmetric difference, activity in a."""
    diff = [len(x ^ y) for x, y in zip(a, b)]
    n = len(diff)
    same = sum(d == 0 for d in diff) / n if n else 0.0
    act = active(a)
    return {"kept_same_fraction": same, "kept_max_symdiff": max(diff) if diff else None, "tokens_with_diff": sum(d > 0 for d in diff),
            "first_diff_positions": [p for p, d in enumerate(diff) if d][:20], "selection_active_tokens": act,
            "pass": bool(n and len(a) == len(b) and same >= same_min and max(diff) <= diff_max and act > 0), "_diff": diff}
