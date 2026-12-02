"""T54 helpers shared by the analysis and the summary (standard library only).

Philox4x32-10 as in astral_ink_sample, the shared-Gumbel match probability, the min-overlap
acceptance, the selector score and the channel labels of a generated sequence.
"""
import math

MASK = 0xFFFFFFFF
STOP = 200006
MARK = {200008: "thinking", 200004: "final", 200049: "tool", 200057: "tool"}
RESET = {200000, 200001, 200002, 200003, 200010}


def philox(c0, c1, k0, k1):
    """First output word of Philox4x32-10 for counter (c0, c1, 0, 0) and key (k0, k1)."""
    c2 = c3 = 0
    for _ in range(10):
        a = 0xD2511F53 * c0
        b = 0xCD9E8D57 * c2
        c0, c1, c2, c3 = ((b >> 32) ^ c1 ^ k0) & MASK, b & MASK, ((a >> 32) ^ c3 ^ k1) & MASK, a & MASK
        k0 = (k0 + 0x9E3779B9) & MASK
        k1 = (k1 + 0xBB67AE85) & MASK
    return c0


def softmax(scores, td):
    """softmax(score / td) in float64."""
    m = max(scores)
    e = [math.exp((s - m) / td) for s in scores]
    z = sum(e)
    return [x / z for x in e]


def shared_gumbel_match(p, q, pout):
    """P(target and draft pick the same token) when both take argmax(log w + g) with one Gumbel g
    per token id. p: target probabilities of the candidates, q: draft probabilities over the same
    candidates (q is zero outside them), pout: target mass outside the candidates.
    For candidate c the event is g_j < g_c + min(log p_c - log p_j, log q_c - log q_j) for every
    other j, which integrates to 1 / (sum_j max(p_j / p_c, q_j / q_c))."""
    total = 0.0
    for c, (pc, qc) in enumerate(zip(p, q)):
        if pc <= 0.0 or qc <= 0.0:
            continue
        s = pout / pc
        for j, (pj, qj) in enumerate(zip(p, q)):
            s += 1.0 if j == c else max(pj / pc, qj / qc)
        total += 1.0 / s
    return total


def min_overlap(p, q):
    """Acceptance of a sampled draft under min(1, p / q) with residual resampling."""
    return sum(min(a, b) for a, b in zip(p, q))


def selector_score(succ_rows, pred_row, gate, cand_v, cap):
    """Scores of the candidates: cap tanh((cand_v + sum_r succ[c][r] pred[prev][r] gate[r]) / cap)."""
    out = []
    for srow, v in zip(succ_rows, cand_v):
        s = sum(a * b * g for a, b, g in zip(srow, pred_row, gate)) + v
        out.append(cap * math.tanh(s / cap) if cap > 0 else s)
    return out


def first_argmax(xs):
    best = 0
    for i, x in enumerate(xs):
        if x > xs[best]:
            best = i
    return best


def channels(gen, raw=False):
    """Label of each generated position: the channel in effect when that token is predicted.
    The prompt ends between messages. raw: plain text continuation, no chat structure."""
    if raw:
        return ["raw"] * len(gen)
    out, state = [], "header"
    for t in gen:
        out.append(state)
        if t in RESET:
            state = "header"
        elif t in MARK:
            state = MARK[t]
    return out
