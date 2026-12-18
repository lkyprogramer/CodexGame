#!/usr/bin/env python3
"""Validate the artifacts of one T53 stage without a GPU."""
from collections import Counter
import csv
import json
import math
from pathlib import Path
import re
import sqlite3
import sys

DECIMAL = r"([0-9]+(?:\.[0-9]+)?)"


def one(lines, prefix, pattern):
    candidates = [line for line in lines if line.startswith(prefix)]
    if len(candidates) != 1:
        raise ValueError(f"expected one {prefix!r} record, found {len(candidates)}")
    match = re.fullmatch(pattern, candidates[0])
    if match is None:
        raise ValueError(f"malformed {prefix!r} record: {candidates[0]}")
    return match


def require(condition, message):
    if not condition:
        raise ValueError(message)


def generated(lines, prefix, count):
    tokens = json.loads(one(lines, prefix, re.escape(prefix) + r" (\[.*\])")[1])
    require(len(tokens) == count and all(type(t) is int and t >= 0 for t in tokens),
            f"expected {count} generated token IDs in {prefix!r}")


def validate_log(mode, lines, prompt, output):
    if mode in ("plain", "prefill"):
        timing = one(lines, "prompt ", rf"prompt (\d+) tok in {DECIMAL} s; decode (\d+) tok at {DECIMAL} tok/s")
        require((int(timing[1]), int(timing[3])) == (prompt, output - 1),
                f"expected prompt={prompt}, decode={output - 1}: {timing[0]}")
        require(float(timing[2]) > 0 and (output == 1 or float(timing[4]) > 0),
                f"invalid plain timing: {timing[0]}")
        generated(lines, "tokens:", output)
        if mode == "prefill":
            warm = one(lines, "prefill ", rf"prefill (\d+) tokens: {DECIMAL} ms(?: \({DECIMAL} tok/s\))?")
            require(int(warm[1]) > 0 and float(warm[2]) > 0, f"invalid warm prefill: {warm[0]}")
            return warm[0]
        return timing[0]
    timing = one(lines, "run ", rf"run 0: prefill (\d+) tok {DECIMAL} ms; decode (\d+) tok in {DECIMAL} s = {DECIMAL} tok/s; (\d+) rounds, .+")
    require((int(timing[1]), int(timing[3])) == (prompt, output - 1),
            f"expected prompt={prompt}, decode={output - 1}: {timing[0]}")
    require(float(timing[2]) > 0 and float(timing[5]) > 0 and int(timing[6]) > 0,
            f"invalid speculative timing: {timing[0]}")
    generated(lines, "spec tokens:", output)
    if mode == "spec":
        plain = one(lines, "plain decode ", rf"plain decode (\d+) tok at {DECIMAL} tok/s; spec output equals plain greedy for the first (\d+) / (\d+) tokens")
        require((int(plain[1]), int(plain[4])) == (output - 1, output) and
                float(plain[2]) > 0 and int(plain[3]) <= output,
                f"expected plain decode={output - 1}, total={output}: {plain[0]}")
        return timing[0] + " | " + plain[0]
    return timing[6] if mode == "spec-trace" else timing[0]


def validate_t21(run_root, lines):
    one(lines, "burst rc=", "burst rc=0")
    runs = list(run_root.iterdir())
    latest = Path((run_root / "LATEST").read_text().strip()).resolve()
    require(latest.parent == run_root.resolve() and latest.is_dir(), "invalid T21 LATEST directory")
    require({p.resolve() for p in runs} == {latest, run_root.resolve() / "LATEST"}, "unexpected T21 run outputs")
    ids = json.loads((latest / "ids.json").read_text())
    expected = {(row["set"], row["case"]): len(row["ids"]) for row in ids}
    require(len(expected) == len(ids) and Counter(k[0] for k in expected) == {"sn": 21, "sc": 11, "ln": 4, "lc": 4},
            "invalid T21 workload coverage")
    results = [json.loads(line) for line in (latest / "burst.jsonl").read_text().splitlines()]
    counts = Counter((row["set"], row["case"]) for row in results)
    require(counts == Counter({key: 1 for key in expected}), "missing, repeated, or extra T21 results")
    for row in results:
        key = row["set"], row["case"]
        require(row["rep"] == 0 and type(row["n"]) is int and row["n"] == 512 and
                0 < row["decode_tps"] < math.inf and
                row["prompt_tokens"] == expected[key] and row["finish_reason"] == "length",
                f"invalid T21 measurement for {key}")
    rounds = (latest / "burst.rounds.jsonl").read_text().splitlines()
    require(rounds, "empty T21 burst.rounds.jsonl")
    startup = int((latest / "burst.startup_rounds").read_text())
    report = (latest / "report.txt").read_text().splitlines()
    one(report, "burst: mapped ", f"burst: mapped {len(ids) + 1} requests from {len(rounds) - startup} rounds, excluded {startup} startup rounds")
    print(latest)


def main(args):
    mode, log, *values = args
    if mode == "trace-csv":
        with open(log, newline="") as source:
            rows = csv.reader(source)
            header, first = next(rows, []), next(rows, [])
        require(header and len(first) == len(header) and any(first), "no kernel data in trace CSV")
        return
    if mode == "trace-db":
        uri = Path(log).resolve().as_uri() + "?mode=ro"
        with sqlite3.connect(uri, uri=True) as db:
            tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
            # Graph-level captures may have graph trace rows instead of individual kernels.
            data_tables = set(tables) & {"CUPTI_ACTIVITY_KIND_KERNEL", "CUPTI_ACTIVITY_KIND_RUNTIME", "CUPTI_ACTIVITY_KIND_GRAPH_TRACE"}
            require(any(db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone() for table in data_tables),
                    "no CUDA activity in trace export")
        return
    lines = Path(log).read_text().splitlines()
    if mode == "empty":
        for count in (1, 10, 100, 500, 1000):
            timing = one(lines, f"chain {count} kernels:", rf"chain {count} kernels: median {DECIMAL} us")
            require(float(timing[1]) > 0, f"invalid empty chain timing: {timing[0]}")
        timing = one(lines, "per kernel ", rf"per kernel {DECIMAL} us \(1000 vs 1\); 991 kernels {DECIMAL} ms")
        require(float(timing[1]) > 0, f"invalid per-kernel timing: {timing[0]}")
        print(timing[0])
    elif mode == "t21":
        validate_t21(Path(values[0]), lines)
    else:
        prompt, output, *warm = map(int, values)
        result = validate_log(mode, lines, prompt, output)
        if warm:
            require(result.startswith(f"prefill {warm[0]} tokens:"), f"expected warm prefill={warm[0]}: {result}")
        print(result)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
        sys.exit(str(exc))
