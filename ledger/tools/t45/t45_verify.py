#!/usr/bin/env python3
"""Reconstruct each real verify row's branch and compare it with single-token decode."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import struct
import sys


def load_jobs(path, trailing, vocab):
    jobs = {}
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        name, lengths, tokens = line.split("\t")
        lens = list(map(int, lengths.split(",")))
        ids = list(map(int, tokens.split()))
        if (not re.fullmatch(r"[\w-]+", name, re.ASCII) or name in jobs
                or len(lens) < 2 or lens[0] < 1 or sorted(set(lens)) != lens
                or lens[-1] + trailing > len(ids) or any(not 0 <= t < vocab for t in ids)):
            raise ValueError(f"invalid frozen verify case {name!r}")
        jobs[name] = (lens, ids)
    if not jobs:
        raise ValueError("empty frozen verify manifest")
    return jobs


def branches(jobs, evidence, k):
    positions = {name: lens[0] for name, (lens, _) in jobs.items()}
    result = {}
    covered = set()
    rejected = set()
    resumed = set()
    pending = set()
    for line in evidence.read_text().splitlines():
        r = json.loads(line)
        name, p, inputs, outputs = (r[key] for key in ("case", "pos", "inputs", "outputs"))
        if name not in jobs or type(p) is not int or p != positions[name]:
            raise ValueError(f"unexpected, duplicate or missing verify round at {name}:{p}")
        lens, ids = jobs[name]
        if p >= lens[-1] or len(inputs) != k + 1 or inputs[0] != ids[p] or not 1 <= len(outputs) <= k + 1:
            raise ValueError(f"invalid verify round input at {name}:{p}")
        first_rejected = next((i for i in range(1, k + 1) if inputs[i] != ids[p + i]), k + 1)
        if (len(outputs) != first_rejected or outputs != ids[p + 1:p + 1 + first_rejected]
                or any(type(t) is not int or t < 0 for t in inputs + outputs)):
            raise ValueError(f"inconsistent accept/reject boundary at {name}:{p}")
        branch = f"{name}_r{p}"
        row_lengths = list(range(p + 1, p + k + 2))
        result[branch] = ([lens[0]] + row_lengths, ids[:p] + inputs)
        positions[name] = p + first_rejected
        # A requested committed position must traverse exactly one accepted-path row.
        covered.update((name, l) for l in lens[1:] if p < l <= positions[name])
        if name in pending:
            resumed.add(name)
            pending.remove(name)
        if first_rejected <= k:
            rejected.add(name)
            pending.add(name)
    if covered != {(name, l) for name, (lens, _) in jobs.items() for l in lens[1:]}:
        raise ValueError("missing frozen verify positions")
    if not rejected or not resumed:
        raise ValueError("no branch with rejection and a subsequent verify round")
    return result


def compare(reference, verify, planned, k, vocab, atol):
    expected = {
        f"{branch}_{length}": (branch, length, row)
        for branch, (lengths, _) in planned.items()
        for row, length in enumerate(lengths[1:])
    }
    if {p.name for p in verify.glob("*.f32")} != {f"{stem}.verify{k}.f32" for stem in expected}:
        raise ValueError("missing or unexpected real verify row file")
    if {p.name for p in reference.glob("*.f32")} != {f"{stem}.decode.f32" for stem in expected}:
        raise ValueError("missing or unexpected decode row file")
    count_per_row = [0] * (k + 1)
    for stem, (branch, length, row) in expected.items():
        a = (reference / f"{stem}.decode.f32").read_bytes()
        b = (verify / f"{stem}.verify{k}.f32").read_bytes()
        if len(a) != 4 * vocab or len(b) != 4 * vocab:
            raise ValueError(f"{stem}: expected {vocab} raw f32 values on both paths")
        left = struct.unpack(f"<{vocab}f", a)
        right = struct.unpack(f"<{vocab}f", b)
        if any(not math.isfinite(x) for values in (left, right) for x in values):
            raise ValueError(f"{stem}: non-finite logit")
        if a != b:
            worst = max(abs(x - y) for x, y in zip(left, right))
            left_top = max(range(vocab), key=left.__getitem__)
            right_top = max(range(vocab), key=right.__getitem__)
            if atol == 0 or worst > atol or left_top != right_top:
                raise ValueError(
                    f"{branch} length {length} row {row}: max raw logit difference {worst:g}, "
                    f"argmax {left_top}/{right_top}, atol {atol:g}"
                )
        count_per_row[row] += 1
    return count_per_row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=("freeze", "plan", "judge"))
    ap.add_argument("manifest", type=Path)
    ap.add_argument("run", type=Path)
    ap.add_argument("--k", type=int, required=True)
    ap.add_argument("--vocab", type=int, default=200058)
    ap.add_argument("--atol", type=float, default=0.0)
    ap.add_argument("--required-position", type=int, action="append", default=[])
    ap.add_argument("--source", type=Path, help="t45_freeze.py provenance")
    a = ap.parse_args()
    if a.k < 1 or a.vocab < 2 or not math.isfinite(a.atol) or a.atol < 0:
        ap.error("positive k, vocabulary >= 2 and finite nonnegative tolerance required")
    try:
        jobs = load_jobs(a.manifest, a.k + 1, a.vocab)
        frozen = a.run / "rule.json"
        manifest_sha = hashlib.sha256(a.manifest.read_bytes()).hexdigest()
        if a.stage == "freeze":
            required = set(a.required_position)
            context = max(lens[-1] for lens, _ in jobs.values()) + a.k + 16
            if a.source:
                source = json.loads(a.source.read_text())
                if (a.k, a.vocab, manifest_sha) != (source["k"], source["vocab"], source["manifest_sha256"]):
                    raise ValueError("arguments or manifest differ from frozen source provenance")
                required.update(source["required_query_positions"])
                if source["swa_ring_rows"] >= context:
                    raise ValueError("context does not permit the frozen physical SWA ring wrap")
            requested = {l - 1 for lens, _ in jobs.values() for l in lens[1:]}
            if not required <= requested:
                raise ValueError("frozen manifest omits required query positions")
            # Both paths use exactly the same capacity, with room for a final full verify.
            with frozen.open("x") as f:
                json.dump({"k": a.k, "vocab": a.vocab, "atol": a.atol,
                           "context": context, "manifest_sha256": manifest_sha, "required_position": sorted(required)}, f)
            print(context)
            return 0
        rule = json.loads(frozen.read_text())
        if (a.k, a.vocab, a.atol, manifest_sha) != (rule["k"], rule["vocab"], rule["atol"], rule["manifest_sha256"]):
            raise ValueError("arguments differ from frozen rule")
        verify = a.run / "verify/rows"
        planned = branches(jobs, verify / "rounds.jsonl", a.k)
        if any(not 0 <= t < a.vocab for _, ids in planned.values() for t in ids):
            raise ValueError("verify round contains an out-of-vocabulary input")
        if a.stage == "plan":
            manifest = a.run / "decode.tsv"
            with manifest.open("x") as f:
                for key, (lens, ids) in planned.items():
                    f.write(f"{key}\t{','.join(map(str, lens))}\t{' '.join(map(str, ids))}\n")
        else:
            # Exact match against the prefixes actually given to the decode path.
            if load_jobs(a.run / "decode.tsv", 0, a.vocab) != planned:
                raise ValueError("decode manifest differs from observed verify branches")
            counts = compare(a.run / "decode", verify, planned, a.k, a.vocab, a.atol)
            print(f"verify rows by index: {counts} across {len(planned)} rounds")
    except (OSError, ValueError, KeyError, TypeError) as err:
        print(f"Verify validation FAIL: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
