#!/usr/bin/env python3
"""Read the pre-receipt T53 layout (base, kv8, fill, pf); emit a per-cell TSV.

Pass a local copy of the original logs. No CUDA or Nsight execution is needed.
"""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
import re
import sys

# Isolated Python mode also supports running this file directly.
here = Path(__file__).resolve().parent
sys.path[:0] = [str(here), str(here.parent / "t21")]
from t53_validate import DECIMAL, one, require, validate_log
from t21_rounds import split_requests

LENGTHS = (1000, 32768, 65536, 122624, 130944, 204800)
REPS = (1, 2, 3)


def audit(root):
    rows = []
    sequences = defaultdict(dict)

    def record(section, cell, state, memory="-", detail=""):
        rows.append((section, cell, state, memory, detail))

    def summary_line(relative, prefix):
        candidates = [line for line in (root / relative).read_text().splitlines() if line.startswith(prefix)]
        require(len(candidates) == 1, f"{relative}: expected one {prefix!r}, found {len(candidates)}")
        return candidates[0]

    def log_cell(section, cell, mode, prompt, budget, receipt=None, memory="-", key=None):
        try:
            lines = (root / f"{cell}.log").read_text().splitlines()
            validate_log(mode, lines, prompt, budget)
            token_prefix = "tokens:" if mode == "plain" else "spec tokens:"
            payload = one(lines, token_prefix, re.escape(token_prefix) + r" (\[.*\])")[1]
            if key is not None:
                content = json.dumps(json.loads(payload), separators=(",", ":")).encode()
                sequences[key[:-1]][key[-1]] = hashlib.sha256(content).hexdigest()[:12]
            if receipt is not None:
                require(receipt == 0, f"logged exit rc={receipt}")
            detail = ""
            if mode == "spec":
                check = one(lines, "plain decode ", r"plain decode .* for the first (\d+) / (\d+) tokens")
                if int(check[1]) != int(check[2]):
                    detail = f"greedy prefix only {check[1]}/{check[2]}"
            record(section, cell, "TIMING_RC0" if receipt is not None else "TIMING_RC_MISSING", memory, detail)
        except (ValueError, OSError) as exc:
            record(section, cell, "INVALID", memory, str(exc))

    def from_summary(section, cell, mode, prompt, budget, name, prefix, memory="-", key=None):
        try:
            line = summary_line(name, prefix)
            status = re.search(r"\brc=(\d+)\b", line)
            require(status is not None, f"{name}: no exit rc for {prefix!r}")
            if memory == "device":
                raw = (root / f"{cell}.log.mem").read_text().splitlines()
                peak = re.search(r"\| peak (\d+)$", line)
                require(raw and all(s.isdecimal() for s in raw) and peak is not None and
                        int(peak[1]) == max(map(int, raw)), f"{cell}: archived peak/sample mismatch")
                memory = "DEVICE_GLOBAL_ONLY"
            log_cell(section, cell, mode, prompt, budget, int(status[1]), memory, key)
        except (ValueError, OSError) as exc:
            record(section, cell, "INVALID", memory, str(exc))

    try:
        empty = one(
            [line.split(" ", 1)[1] for line in (root / "STATUS").read_text().splitlines()],
            "empty rc=", r"empty rc=(\d+)",
        )
        lines = (root / "empty.txt").read_text().splitlines()
        for count in (1, 10, 100, 500, 1000):
            one(lines, f"chain {count} kernels:", rf"chain {count} kernels: median {DECIMAL} us")
        one(lines, "per kernel ", rf"per kernel {DECIMAL} us \(1000 vs 1\); 991 kernels {DECIMAL} ms")
        require(int(empty[1]) == 0, f"empty rc={empty[1]}")
        record("empty", "empty.txt", "TIMING_RC0")
    except (ValueError, IndexError, OSError) as exc:
        record("empty", "empty.txt", "INVALID", detail=str(exc))

    for r in REPS:
        for prompt in LENGTHS:
            for draft in ("plain", "df2", "dsp"):
                for arm in ("cur", "old"):
                    n = 256 if prompt >= 130944 else 128
                    key = "matrix", draft, prompt, r, arm
                    if draft == "dsp" and prompt == 122624:
                        record("matrix", f"m_{arm}_{draft}_{prompt}_{r}", "SKIP_DRAFT_LIMIT")
                    elif draft == "dsp" and prompt == 130944:
                        from_summary("matrix_fill", f"fill/dsp_{prompt}_{arm}_{r}", "spec", prompt, n,
                                     "fill/fill.txt", f"dsp {prompt} {arm} {r} ", "MISSING", key)
                    else:
                        from_summary("matrix", f"m_{arm}_{draft}_{prompt}_{r}",
                                     "plain" if draft == "plain" else "spec", prompt, n, "matrix.txt",
                                     f"{arm} {draft} {prompt} {r} ", "device", key)

        for arm in ("cur", "old"):
            for prompt in (2048, 32768, 130944):
                prefix = f"{arm} {prompt} {r} "
                try:
                    line = summary_line("prefill.txt", prefix)[len(prefix):]
                    warm = one([line], "prefill ", rf"prefill {prompt} tokens: {DECIMAL} ms(?: \({DECIMAL} tok/s\))?")
                    require(float(warm[1]) > 0, "invalid warm prefill time")
                    record("prefill", f"{arm}_{prompt}_{r}", "WARM_TEXT_ONLY", detail="raw generation log and rc were discarded")
                except (ValueError, OSError) as exc:
                    record("prefill", f"{arm}_{prompt}_{r}", "INVALID", detail=str(exc))

        for layout in (1, 4):
            log_cell("rows", f"rows_{layout}_{r}", "spec", 65536, 128)
        for prompt in (32768, 65536, 122624):
            for fmt in ("f16", "kv8"):
                for draft in ("plain", "df2"):
                    cell = f"kv8/{draft}_{prompt}_{fmt}_{r}"
                    try:
                        line = summary_line("kv8/kv8.txt", f"{prompt} {fmt} {r} ")
                        status = re.search(rf"\b{draft} rc=(\d+)\b", line)
                        require(status is not None, "missing KV8 child exit status")
                        require(re.search(r"\bpeak \d+ MiB$", line) is not None, "missing post-exit value")
                        memory = "POST_EXIT_1_MIB" if line.endswith("peak 1 MiB") else "POST_EXIT_DEVICE_VALUE"
                        log_cell("kv8", cell, "plain" if draft == "plain" else "spec-no-check",
                                 prompt, 128, int(status[1]), memory, ("kv8", draft, prompt, r, fmt))
                    except (ValueError, OSError) as exc:
                        record("kv8", cell, "INVALID", detail=str(exc))

    for prompt, n in ((1000, 256), (65536, 64)):
        for trace in ("node", "graph"):
            log_cell("trace", f"tr_{prompt}_{trace}", "plain", prompt, n)
        try:
            line = summary_line(f"plain_untraced_{prompt}.txt", f"prompt {prompt} tok in ")
            one([line], "prompt ", rf"prompt {prompt} tok in {DECIMAL} s; decode 255 tok at {DECIMAL} tok/s")
            record("trace", f"plain_untraced_{prompt}", "TIMING_TEXT_ONLY")
        except (ValueError, OSError) as exc:
            record("trace", f"plain_untraced_{prompt}", "INVALID", detail=str(exc))
    for prompt in (1000, 32768):
        for draft in ("df2", "dsp"):
            log_cell("trace", f"sp_{prompt}_{draft}", "spec-no-check", prompt, 256)
    for prompt in (2048, 32768):
        log_cell("trace", f"pf_{prompt}", "plain", prompt, 1)
    for prompt in (33768, 130944, 204800):
        try:
            line = summary_line("pf/pf.txt", f"{prompt} no kernel data: ")
        except (ValueError, OSError):
            record("prefill_attribution", str(prompt), "KERNEL_DATA_UNVERIFIED")
        else:
            record("prefill_attribution", str(prompt), "NO_KERNEL_DATA", detail=line)
        log_cell("prefill_fill", f"pf/pf_{prompt}", "plain", prompt, 1)
        for r in REPS:
            log_cell("prefill_fill", f"pf/plain_{prompt}.{r}", "plain", prompt, 1)

    for where in (Path(), Path("fill")):
        for arm in ("cur", "old"):
            runs = sorted((root / where / f"t21_{arm}").glob("*/burst.jsonl"))
            for r in REPS:
                cell = where / f"t21_{arm}_{r}"
                try:
                    line = summary_line(where / "t21.txt", f"t21 {arm} {r} ")
                    require(" rc=0 " in line, f"nonzero/missing outer rc: {line}")
                    require(len(runs) == len(REPS), f"expected three chronological {arm} runs, found {len(runs)}")
                    log = (root / cell.with_suffix(".log")).read_text().splitlines()
                    one(log, "burst rc=", "burst rc=0")
                    run = runs[r - 1]
                    ids = json.loads((run.parent / "ids.json").read_text())
                    expected = {(row["set"], row["case"]) for row in ids}
                    data = [json.loads(line) for line in run.read_text().splitlines()]
                    observed = Counter((row["set"], row["case"]) for row in data)
                    require(Counter(s for s, _ in expected) == {"sn": 21, "sc": 11, "ln": 4, "lc": 4} and
                            len(expected) == len(ids) and observed == Counter({key: 1 for key in expected}) and
                            all(row["n"] == 512 and row["rep"] == 0 for row in data), "bad T21 coverage or budget")
                    rounds = [json.loads(line) for line in (run.parent / "burst.rounds.jsonl").read_text().splitlines()]
                    # Both archived engines warm the primary and alternate drafts
                    # with four rounds per draft from the four-token startup prompt.
                    for start in (0, 4):
                        require(len(rounds) > start + 3, "missing archived startup rounds")
                        pos = 4
                        for row in rounds[start:start + 4]:
                            require(row["pos"] == pos and 0 <= row["acc"] <= row["k"], "invalid archived startup rounds")
                            pos += row["acc"] + 1
                    requests = split_requests(rounds, [ids[0], *ids], 8)
                    record("t21_rounds", str(cell), "ATTRIBUTED", detail=f"2 startup drafts × 4 rounds, {len(requests)} HTTP requests")
                    report = (run.parent / "report.txt").read_text()
                    mismatch = re.search(r"\d+ requests in the round log, expected \d+ \(labels skipped\)", report)
                    record("t21", str(cell), "LEGACY_SSE_NO_FINISH_USAGE", detail=mismatch[0] if mismatch else "")
                except (ValueError, KeyError, OSError) as exc:
                    record("t21", str(cell), "INVALID", detail=str(exc))

    for key, arms in sequences.items():
        if len(arms) == 2:
            record("token_pair", "/".join(map(str, key)), "MATCH" if len(set(arms.values())) == 1 else "MISMATCH",
                   detail=" ".join(f"{arm}={fingerprint}" for arm, fingerprint in arms.items()))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    rows = audit(args.archive)
    out = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    out.writerow(("section", "cell", "state", "memory", "detail"))
    out.writerows(rows)
    for key, count in sorted(Counter((section, state) for section, _, state, _, _ in rows).items()):
        print(*key, count, sep="\t", file=sys.stderr)
    return int(any(state == "INVALID" for _, _, state, _, _ in rows))


if __name__ == "__main__":
    sys.exit(main())
