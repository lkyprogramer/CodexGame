#!/usr/bin/env python3
"""Check natural spec/plain token equality and observe a later round after rejection."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import sys

BUDGET = 256
CONFIGS = {"k1": 1, "k3": 3, "k6": 6, "burst": 6, "df2": 7}
GREEDY = ("p00", "p05", "p10")
SAMPLING = ("0.7,1.0", "1.0,0.9")
PAIRED_DRAFTS = {"dspark": CONFIGS["k6"], "dflash2": CONFIGS["df2"]}


def is_token(value):
    return type(value) is int and 0 <= value < 2**32


def tokens(lines, key):
    hits = [line for line in lines if line.startswith(key)]
    if len(hits) != 1:
        raise ValueError(f"missing or duplicate {key}")
    ids = json.loads(hits[0][len(key):])
    if not isinstance(ids, list) or len(ids) != BUDGET or not all(map(is_token, ids)):
        raise ValueError(f"{key} requires {BUDGET} unsigned token IDs")
    return ids


def check_rounds(path, prompt_len, config):
    k_max = CONFIGS.get(config, CONFIGS["burst"])
    pos = prompt_len
    previous_rejected = followed_rejection = False
    for line in path.read_text().splitlines():
        r = json.loads(line)
        if any(type(r[k]) is not int for k in ("pos", "k", "acc")):
            raise ValueError("invalid round position or counts")
        k, accepted = r["k"], r["acc"]
        if (r["pos"] != pos or pos >= prompt_len + BUDGET - 1 or not 1 <= k <= k_max
                or not 0 <= accepted <= k or (config.startswith("k") and k != k_max)):
            raise ValueError(f"unexpected round at position {pos}: {r}")
        if type(r["ms"]) not in (int, float) or not math.isfinite(r["ms"]) or r["ms"] < 0:
            raise ValueError("invalid round timing")
        followed_rejection |= previous_rejected
        previous_rejected = accepted < k
        pos += accepted + 1
    if pos < prompt_len + BUDGET - 1:
        raise ValueError("missing natural rounds")
    return followed_rejection


def check_group(directory, prompt, setting=None):
    prompt_ids = list(map(int, (directory / f"{prompt}.ids").read_text().split()))
    if not prompt_ids or any(not 0 <= t < 2**32 for t in prompt_ids):
        raise ValueError(f"{prompt}: missing or invalid input IDs")
    prefix = f"{prompt}.{setting}" if setting else prompt
    names = list(CONFIGS) + (["seed2"] if setting else [])
    reference = None
    followed_rejection = False
    for config in names:
        stem = f"{prefix}.{config}"
        try:
            lines = (directory / f"{stem}.txt").read_text().splitlines()
            if any(line.lstrip().startswith("forced continuation:") for line in lines):
                raise ValueError("forced generation is ineligible for natural equality")
            decoded = tokens(lines, "spec tokens:")
            plain = tokens(lines, "plain tokens:")
            if decoded != plain:
                first = next(i for i, pair in enumerate(zip(decoded, plain)) if pair[0] != pair[1])
                raise ValueError(f"spec differs from plain at generated offset {first}")
            if config == "seed2":
                if decoded == reference:
                    raise ValueError("different seed produced the same sequence")
            elif reference is None:
                reference = decoded
            elif decoded != reference:
                raise ValueError("same-seed sequence differs across draft configurations")
            followed = check_rounds(directory / f"{stem}.rounds.jsonl", len(prompt_ids), config)
            followed_rejection |= followed and config != "seed2"
            digest = hashlib.sha256(f"spec tokens: {decoded}\n".encode()).hexdigest()
            (directory / f"{stem}.sha").write_text(digest + "\n")
        except (OSError, ValueError, KeyError, TypeError) as err:
            raise ValueError(f"{stem}: {err}") from err
    if not followed_rejection:
        raise ValueError(f"{prefix}: no natural round after a rejected draft")
    digest = (directory / f"{prefix}.k1.sha").read_text().strip()
    print(f"{prefix}: all five configurations matched {BUDGET} plain tokens ({digest}); verified continuation after rejection")


def paired_trace(directory, stem, prompt_len, k):
    lines = (directory / f"{stem}.txt").read_text().splitlines()
    if any(line.lstrip().startswith("forced continuation:") for line in lines):
        raise ValueError("paired draft test requires natural output")
    generated = tokens(lines, "spec tokens:")
    if generated != tokens(lines, "plain tokens:"):
        raise ValueError("spec output differs from plain greedy output")

    rounds = []
    committed = generated[:1]
    for index, line in enumerate((directory / f"{stem}.rounds.jsonl").read_text().splitlines(), start=1):
        r = json.loads(line)
        pos = prompt_len + len(committed) - 1
        accepted = r["acc"]
        if (len(committed) >= BUDGET or any(type(r[field]) is not int for field in ("pos", "k", "acc", "next_pos"))
                or r["pos"] != pos or r["k"] != k or not 0 <= accepted <= k
                or r["next_pos"] != pos + accepted + 1):
            raise ValueError(f"round {index}: invalid verify or device commit boundary")
        if type(r["ms"]) not in (int, float) or not math.isfinite(r["ms"]) or r["ms"] < 0:
            raise ValueError(f"round {index}: invalid timing")
        anchor, proposed, emitted = r["anchor"], r["proposed"], r["emitted"]
        if (not is_token(anchor) or anchor != committed[-1]
                or not isinstance(proposed, list) or len(proposed) != k or not all(map(is_token, proposed))
                or not isinstance(emitted, list) or len(emitted) != accepted + 1 or not all(map(is_token, emitted))
                or emitted[:-1] != proposed[:accepted]
                or (accepted < k and emitted[-1] == proposed[accepted])):
            raise ValueError(f"round {index}: inconsistent proposal, acceptance, emission or next anchor")
        committed.extend(emitted)
        rounds.append((pos, r["next_pos"], k, anchor, proposed, accepted, emitted))
    if committed[:BUDGET] != generated:
        raise ValueError("rounds do not reconstruct the full speculative output")
    return generated, rounds


def check_draft_pair(directory, prompt, draft):
    k = PAIRED_DRAFTS[draft]
    prompt_ids = list(map(int, (directory / f"{prompt}.ids").read_text().split()))
    if not prompt_ids or not all(map(is_token, prompt_ids)):
        raise ValueError(f"{prompt}: missing or invalid input IDs")
    prefix = f"{prompt}.{draft}"
    try:
        baseline, old_rounds = paired_trace(directory, f"{prefix}.baseline", len(prompt_ids), k)
        candidate, new_rounds = paired_trace(directory, f"{prefix}.candidate", len(prompt_ids), k)
        for index, (old, new) in enumerate(zip(old_rounds, new_rounds), start=1):
            if old != new:
                raise ValueError(f"round {index}: baseline {old} differs from candidate {new}")
        if len(old_rounds) != len(new_rounds) or baseline != candidate:
            raise ValueError("round count or final sequence differs across the pair")
        accepted = sum(r[5] for r in old_rounds)
        if accepted == 0:
            raise ValueError("no draft token was accepted")
        print(f"{prefix}: matched {len(old_rounds)} rounds, {accepted} accepted drafts, {BUDGET} final tokens")
        return any(r[5] < k for r in old_rounds[:-1])
    except (OSError, ValueError, KeyError, TypeError) as err:
        raise ValueError(f"{prefix}: {err}") from err


def check_archive(path):
    rows = {}
    for line in path.read_text().splitlines():
        m = re.fullmatch(r"(p\d+)\.([^.]+)\.sha ([0-9a-f]{16})", line)
        if m or ".sha " in line:
            if not m or (m[1], m[2]) in rows:
                raise ValueError("malformed or duplicate archived SHA")
            rows[(m[1], m[2])] = m[3]
    if rows.keys() != {(p, c) for p in GREEDY for c in CONFIGS}:
        raise ValueError("missing or unexpected archived case")
    if any(len({rows[(p, c)] for c in CONFIGS}) != 1 for p in GREEDY):
        raise ValueError("archived SHA differs across configurations")


def check_sampling_archive(path):
    rows = {}
    for line in path.read_text().splitlines():
        if "T,top_p" not in line:
            continue
        m = re.fullmatch(
            r"(p\d+) T,top_p ([^ ]+): 1 distinct SHA over 5 configs \(([0-9a-f]{16})\), other seed ([0-9a-f]{16}); acceptance ([0-9.]+)%",
            line)
        if not m or (m[1], m[2]) in rows or m[3] == m[4] or not 0 <= float(m[5]) <= 100:
            raise ValueError("invalid, repeated or non-discriminating archived sampling SHA")
        rows[m[1], m[2]] = m[3], m[4]
    if rows.keys() != {(p, s) for p in GREEDY[:2] for s in SAMPLING}:
        raise ValueError("missing or unexpected archived sampling case")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input", type=Path)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--sampling", action="store_true")
    mode.add_argument("--archive", action="store_true")
    mode.add_argument("--archive-sampling", action="store_true")
    mode.add_argument("--paired-draft", action="store_true")
    a = ap.parse_args()
    try:
        if a.archive:
            check_archive(a.input)
            print("Archived T45 SHA records agree across 3 prompts and 5 configurations")
        elif a.archive_sampling:
            check_sampling_archive(a.input)
            print("Archived T50 SHA summaries cover 2 prompts and 2 sampling settings")
        elif a.paired_draft:
            for draft in PAIRED_DRAFTS:
                followed = [check_draft_pair(a.input, prompt, draft) for prompt in GREEDY]
                if not any(followed):
                    raise ValueError(f"{draft}: no round observed after a rejected draft")
            print("Matched natural DSpark and DFlash2 proposal traces including continuation after rejection")
        elif a.sampling:
            for p in GREEDY[:2]:
                for setting in SAMPLING:
                    check_group(a.input, p, setting)
        else:
            for p in GREEDY:
                check_group(a.input, p)
    except (OSError, ValueError, KeyError, TypeError) as err:
        print(f"Token validation FAIL: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
