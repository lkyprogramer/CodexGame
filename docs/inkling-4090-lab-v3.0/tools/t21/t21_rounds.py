"""Attribute sequential Astral speculative rounds to fixed-budget requests."""
import math

OUTPUT_TOKENS = 512


def split_requests(rounds, order, startup):
    """Consume each round exactly once, using the logged number of accepted drafts.

    Astral advances by accepted drafts plus one target token per round. Prefill
    emits the first output token and each last round may run past the budget.
    """
    if not 0 <= startup <= len(rounds):
        raise ValueError("startup round count exceeds the log")
    cursor = startup
    requests = []
    for case in order:
        pos = len(case["ids"])
        end = pos + OUTPUT_TOKENS - 1
        start = cursor
        while pos < end:
            if cursor >= len(rounds):
                raise ValueError(f"missing round for {case['set']}/{case['case']} at pos {pos}")
            row = rounds[cursor]
            if (type(row["pos"]) is not int or row["pos"] != pos or
                type(row["k"]) is not int or type(row["acc"]) is not int or
                not 0 <= row["acc"] <= row["k"] or not 0 < row["ms"] < math.inf):
                raise ValueError(f"invalid round for {case['set']}/{case['case']} at pos {pos}: {row}")
            cursor += 1
            pos += row["acc"] + 1
        requests.append(rounds[start:cursor])
    if cursor != len(rounds):
        raise ValueError(f"{len(rounds) - cursor} rounds left after {len(order)} requests")
    return requests
