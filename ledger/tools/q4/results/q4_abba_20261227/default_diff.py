"""Append the first request on BOTH sides of every default-sampling grade split, on the bench only."""
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path.home() / "inkling-lab-v3/scratch/v2"))
import capture_gw as gw


def read(path, key):
    return map(json.loads, (path/(key+".jsonl")).open())


def collect(path, wanted):
    records = {}
    runs = [r for r in read(path, "runs") if (r["task"],r["rep"]) in wanted]
    assert len(runs) == len(wanted)
    for cap in (path/"qwen").glob("serve.*/capture"):
        blobs = gw.load_blobs(str(cap))
        for x in sorted(gw.records(str(cap)),key=lambda x:x["ts"]):
            trial = next((r for r in runs if r["t0"] <= x["ts"] <= r["t1"]),None)
            if not trial:
                continue
            runs.remove(trial)
            req = gw.restore(x,blobs)
            assert "seed" not in req
            records[x["reply"]["id"]] = (trial["task"], trial["rep"]), req, int(x["ts"])
    assert not runs
    data = {}
    for x in read(path,"requests"):
        if x["event"] != "request_end" or x["data"].get("phase") != "worker" or x["request_id"] not in records:
            continue
        n = int(x["request_id"].split("-")[-1])
        key, req, received = records.pop(x["request_id"])
        # P1 used Unix seconds at sampling. Gateway receipt is an estimate,
        # confirmed only when the replay matches the recorded worker output.
        if path.name.startswith("p1fix_") or ("_default_A" in path.name and "_int_" not in path.name):
            req["seed"] = received ^ (n << 40)
        else:
            req["seed"] = int(x["boot"],16) ^ (((n << 40) | (n >> 24)) & ((1<<64)-1))
        v = x["data"]
        data[key] = [path.name, key[0], req, v["prompt"],v["tokens"],v["finish"],v["reused_tokens"]]
    assert set(data) == wanted
    return data


prefix, rounds, out, *previous = sys.argv[1:]
for paths in ([list(map(Path, previous))] if previous else []) + [
        [Path(f"{prefix}_default_{arm}{rep}") for arm in "AB"] for rep in range(1,int(rounds)+1)]:
    a,b = [{(x["task"],x["rep"]):x["ok"] for x in read(p,"merged")} for p in paths]
    assert a.keys()==b.keys()
    wanted = {k for k in a if a[k] != b[k]}
    stats = Counter()
    left,right = (collect(p,wanted) for p in paths)
    for k in sorted(wanted):
        x, y = left[k], right[k]
        stats["splits"] += 1
        stats["same_prompt"] += int(x[3] == y[3])
        stats["same_output"] += int(x[4:6] == y[4:6])
        stats["distinct_seed"] += int(x[2]["seed"] != y[2]["seed"])
        if out != "-":
            with (Path(out)/"selected.jsonl").open("a") as f:
                print(json.dumps(x),file=f)
                print(json.dumps(y),file=f)
    print(paths[0].name,dict(stats))
