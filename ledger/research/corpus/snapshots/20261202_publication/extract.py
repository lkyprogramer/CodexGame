"""Emit numeric witnesses from the pinned public evaluation ZIP and arXiv table."""
import hashlib
import json
from pathlib import Path
import re
import sys
import zipfile


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rightnow(path):
    expected = "73ca869d9f90614260d2c7a66a9b6aaa6e7fc2e4cc827e570f7bebe0a61356a3"
    if sha(path) != expected:
        raise ValueError("Unexpected RightNow evaluation archive")
    with zipfile.ZipFile(path) as archive:
        def read(name):
            return json.loads(archive.read(name + ".json"))

        runs = [set(read(f"deep/att-{i}/summary")["resolved_ids"]) for i in range(1, 33)]
        selected = {n: set(read(f"agent/deepA-n{n}/summary")["resolved_ids"])
                    for n in (2, 4, 8, 16, 32)}
        tasks = read("agent/deepA-n8/select")["tasks"]
        rows = []
        for task in tasks:
            key = task["instance_id"]
            rows.append({"id": key, "passing_attempts": [i for i, ids in enumerate(runs, 1) if key in ids],
                         "rule_a_passes_at_n": [n for n, ids in selected.items() if key in ids]})
        stock = read("raw/parity/stock")["rows"]
        parity = {}
        for arm in ("stock-again", "dspark", "dflash-keepcap", "dflash"):
            actual = read("raw/parity/" + arm)["rows"]
            if len(actual) != len(stock) or len(stock) != 200:
                raise ValueError("Incomplete token sequences")
            # Per-case comparison covers the entire sequence including its length.
            parity[arm] = [a["ids"] == b["ids"] for a, b in zip(stock, actual)]
        times = [json.loads(l) for l in archive.read("alone/timing.jsonl").splitlines()]
    if len({r["id"] for r in rows}) != len(rows) or len(rows) != 100:
        raise ValueError("Incomplete or repeated task IDs")
    return {"url": "https://huggingface.co/RightNowAI/RightNow-Mini/resolve/7c3bd43e96c3a03e2d0a63182c910d842aceed62/results/data.zip",
            "sha256": expected, "tasks": rows, "same_token_sequence_as_stock_by_row": parity,
            "isolated_n8": [{k: t[k] for k in ("instance_id","seconds","attempts_with_patch")} for t in times]}


def tvp(path):
    text = path.read_text()
    rows = {}
    for line in text.splitlines():
        match = re.match(r"\s*(TVP?, top-16)\s*&\s*(?:\\textbf\{)?([0-9.]+)", line)
        if match:
            rows[match[1]] = float(match[2])
    if set(rows) != {"TV, top-16", "TVP, top-16"}:
        raise ValueError("Missing DFlash2 fine-tuning table rows")
    return {"url": "https://arxiv.org/src/2611.00588v1",
            "member": "sections/appendix/results_tables/tab_dflash2_ft.tex",
            "member_sha256": sha(path), "target": "Qwen3.8-27B", "draft": "DFlash2",
            "temperature": 1, "metric": "tau", "rows": rows}


if __name__ == "__main__":
    archive, table = map(Path, sys.argv[1:])
    print(json.dumps({"rightnow": rightnow(archive), "tvp": tvp(table)}, ensure_ascii=False, indent=2))
