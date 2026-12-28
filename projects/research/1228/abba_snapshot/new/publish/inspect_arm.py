"""Check trial coverage, actual seeds, and worker inputs. Keep request signatures private."""
from collections import Counter, defaultdict
from pathlib import Path
import hashlib
import json
import sys

run, window, key, gwdir = sys.argv[1:]
sys.path.insert(0, gwdir)
import capture_gw as gw

d = Path(run)
root = Path(window)
mode, arm = key.split("_")
rep = int(arm[1])
names = (root / "names.txt").read_text().splitlines()


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def read_rows(name):
    with (d / (name + ".jsonl")).open() as f:
        return [json.loads(line) for line in f]


runs, graded, results = map(read_rows, ("runs", "grades", "merged"))
for group in runs, graded, results:
    assert len(group) == 55 and {x["task"] for x in group} == set(names)
    assert all(x["rep"] == rep and x.get("think", x.get("think_level")) == "high" and x["arm"] == "qwen" for x in group)
assert [x["task"] for x in runs] == names
assert {x["task"]: bool(x["ok"]) for x in graded} == {x["task"]: x["ok"] for x in results}
counts = Counter()
by_id = {}
private = defaultdict(list)
for cap in (d / "qwen").glob("serve.*/capture"):
    blobs = gw.load_blobs(str(cap))
    for x in sorted(gw.records(str(cap)), key=lambda x: x["ts"]):
        trials = [r for r in runs if r["t0"] <= x["ts"] <= r["t1"]]
        assert len(trials) == 1
        task = trials[0]["task"]
        ordinal = len(private[task]) + 1
        item = {}
        private[task].append(item)
        counts["calls"] += 1
        if "request" not in x or not x.get("reply", {}).get("complete") or x.get("truncated") or x.get("status") != 200:
            counts["incomplete"] += 1
            if not trials[0]["timeout"]:
                counts["unexpected"] += 1
            continue
        assert x["path"] == "/v1/chat/completions"
        b = gw.restore(x, blobs)
        if mode == "paired":
            domain = f"tb1-abba-v1 {task} high {rep} {ordinal}".encode()
            assert b["seed"] == int.from_bytes(hashlib.sha256(domain).digest()[:8], "big")
        else:
            assert "seed" not in b
        counts["verified"] += 1
        rid = x["reply"]["id"]
        assert rid not in by_id
        by_id[rid] = item
        item["params"] = digest({k: b.get(k) for k in ("temperature", "top_p", "top_k", "seed", "max_tokens", "stop", "reasoning_effort")})
        item["last_role"] = b["messages"][-1]["role"]
        item["last_body"] = digest(b["messages"][-1].get("content"))
with (d / "requests.jsonl").open() as f:
    for line in f:
        r = json.loads(line)
        if r["event"] != "request_end" or r["data"].get("phase") != "worker":
            continue
        v = r["data"]
        counts["worker"] += 1
        counts["merged"] += int(v["merged"][0] != 0)
        if r["request_id"] not in by_id:
            counts["unpaired"] += 1
            continue
        item = by_id.pop(r["request_id"])
        assert v["prompt"] is not None and v["tokens"] is not None
        item.update(prompt=digest(v["prompt"]), output=digest(v["tokens"]), finish=v["finish"],
                    cached=v["reused_tokens"], length=len(v["tokens"]))
        counts["tokens"] += len(v["tokens"])
        counts["forced"] += int(bool(v.get("think_forced")))
        counts["errors"] += int(v["finish"] == "error")
assert not by_id and all(x["requests"] == len(private[x["task"]]) > 0 for x in results)
assert counts["unpaired"] <= counts["incomplete"] and not counts["errors"] and not counts["unexpected"], counts
(d / "fingerprints.json").write_text(json.dumps(private))
print(key, "passed", sum(x["ok"] for x in results), "of 55", "timeouts", sum(x["timeout"] for x in results), dict(counts))
