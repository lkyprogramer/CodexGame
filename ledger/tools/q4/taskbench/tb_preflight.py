"""Read-only completeness checks before tb_replay.py cmp or tb_merge.py."""
import argparse
import json
import math
from collections import Counter, defaultdict
from pathlib import Path


class InvalidEvidence(ValueError):
    """Messages contain only fixed labels, never fields from the request."""


def require(condition, reason):
    if not condition:
        raise InvalidEvidence(reason)


def rows(path):
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            require(isinstance(row, dict), "invalid record")
            yield row


def nonnegative(x):
    return type(x) in (int, float) and math.isfinite(x) and x >= 0


def duration(x):
    return nonnegative(x) and x > 0


def replay(source, root):
    frozen = []
    count_by_task, tool_time = Counter(), {}
    for i, row in enumerate(rows(source)):
        task, out = row["task"], row["out"]
        require(type(row["i"]) is int and row["i"] == i and isinstance(task, str)
                and task and type(out) is int and out > 0, "invalid frozen request")
        require(type(row["k"]) is int and row["k"] == count_by_task[task],
                "invalid per-task request order")
        other = row["other_s"]
        require(nonnegative(other) and tool_time.setdefault(task, other) == other,
                "invalid or inconsistent recorded tool time")
        count_by_task[task] += 1
        frozen.append((task, out))
    require(frozen, "empty set")
    files = [root / name for name in ("1.A.jsonl", "2.B.jsonl", "3.B.jsonl", "4.A.jsonl")]
    require(len({(s.st_dev, s.st_ino) for s in map(Path.stat, files)}) == 4, "reused arm")
    times = []
    reference = []
    missing, changed = [], []
    for arm, path in enumerate(files):
        sums = defaultdict(float)
        count = absent = different = 0
        for i, row in enumerate(rows(path)):
            require(i < len(frozen) and type(row["i"]) is int and row["i"] == i,
                    "request order or count")
            task, out = frozen[i]
            require(row["task"] == task and type(row["status"]) is int and row["status"] == 200,
                    "task or status")
            require(all(type(row[k]) is int and row[k] == out for k in ("out", "want")),
                    "length mismatch")
            first = row.get("first_s")
            require(duration(row["s"]) and (first is None or
                    duration(first) and first <= row["s"]), "invalid duration")
            sums[task] += row["s"]
            cached = row.get("cached")
            require(cached is None or type(cached) is int and cached >= 0, "invalid cache")
            absent += cached is None
            if arm == 0:
                reference.append(cached)
            elif cached is not None and reference[i] is not None:
                different += cached != reference[i]
            count += 1
        require(count == len(frozen), "incomplete arm")
        times.append(sums)
        missing.append(absent)
        changed.append(different)

    tasks = sorted(times[0])
    totals = [sum(t[name] for name in tasks) for t in times]
    a, b, c, d = totals
    require(all(map(duration, [*totals, d / a, c / b])), "invalid total")
    stable = .99 <= d / a <= 1.01 and .99 <= c / b <= 1.01
    report = dict(status="PASS" if stable else "BLOCKED", tasks=len(tasks), requests=len(frozen),
                  a_over_a=d / a, b_over_b=c / b,
                  cache_missing=missing, cache_changed_vs_first=changed)
    if stable:
        # With the same complete set each time, the per-task means sum to the arm mean.
        ratio = (b + c) / (a + d)
        require(duration(ratio), "invalid ratio")
        report["b_over_a"] = ratio
    return report


def real(source, root, reps):
    suite = json.loads(source.read_text(encoding="utf-8"))
    tasks = [r["task"] for r in suite["tasks"]]
    require(suite["suite"] in ("tb1", "tb2") and tasks and all(isinstance(t, str) and t for t in tasks)
            and len(set(tasks)) == len(tasks), "invalid suite")
    require(min(reps) > 0 and len(set(reps)) == len(reps), "invalid repetitions")
    expected = {("qwen", task, "high", rep) for task in tasks for rep in reps}

    windows = []

    def index(filename, field):
        values = {}
        for row in rows(root / filename):
            key = (row["arm"], row["task"], row["think"], row["rep"])
            require(type(row["rep"]) is int and key in expected and key not in values,
                    "unexpected or duplicate attempt")
            require(type(row[field]) is bool, "invalid flag")
            if field == "timeout":
                start, end = row["t0"], row["t1"]
                require(nonnegative(start) and nonnegative(end) and start < end,
                        "invalid attempt time window")
                windows.append((start, end))
            values[key] = row[field]
        require(values.keys() == expected, "incomplete attempts")
        return values

    timeout = index("runs.jsonl", "timeout")
    ok = index("grades.jsonl", "ok")
    # tb_merge.py includes both ends when it assigns a gateway request by timestamp.
    windows.sort()
    require(all(left[1] < right[0] for left, right in zip(windows, windows[1:])),
            "overlapping attempt time windows")
    ambiguous = sum(timeout[k] and ok[k] for k in expected)
    if ambiguous:
        return dict(status="BLOCKED", attempts=len(expected), timed_out_with_pass=ambiguous)
    return dict(status="PASS", attempts=len(expected), timeouts=sum(timeout.values()), solved=sum(ok.values()))


def main():
    parser = argparse.ArgumentParser()
    modes = parser.add_subparsers(required=True)
    for mode in (replay, real):
        sub = modes.add_parser(mode.__name__)
        sub.set_defaults(check=mode)
        sub.add_argument("source", type=Path)
        sub.add_argument("root", type=Path)
        if mode is real:
            sub.add_argument("reps", type=int, nargs="+")
    args = vars(parser.parse_args())
    check = args.pop("check")
    try:
        result = check(**args)
    except InvalidEvidence as error:
        result = dict(status="FAIL", error=str(error))
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError, RecursionError):
        result = dict(status="FAIL", error="invalid or incomplete input")
    print(json.dumps(result, allow_nan=False))
    return int(result["status"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
