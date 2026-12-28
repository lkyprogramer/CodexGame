"""Replay each side of every first divergence. Compare actual worker data locally on the GPU host."""
from collections import Counter
import http.client
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path.home() / "inkling-lab-v3/scratch/v2"))
import capture_gw as gw

d = Path(sys.argv[1])
selection = list(map(json.loads, (d / "selected.jsonl").open()))
assert len(selection) > 0
if sys.argv[2] == "serve":
    with (d / (sys.argv[3] + ".map")).open("x") as ids:
        for _, _, body, *_ in selection:
            assert "seed" in body and body["stream"]
            con = http.client.HTTPConnection("127.0.0.1", 18355, timeout=600)
            con.request("POST", "/v1/chat/completions", json.dumps(body), {"Content-Type": "application/json"})
            resp = con.getresponse()
            assert resp.status == 200
            obj, _ = gw.assemble(resp.read())
            con.close()
            assert obj["complete"]
            print(obj["id"], file=ids, flush=True)
    print("REPLAY_OK")
    sys.exit()


def readback(arm):
    order = (d / (arm + ".map")).read_text().splitlines()
    records = {x["request_id"]: x["data"] for x in map(json.loads, (d/(arm+"_seen_requests.jsonl")).open())
               if x["event"] == "request_end" and x["data"].get("phase") == "worker"}
    assert len(order) == len(selection) and set(order) == records.keys()
    return [records[k] for k in order]


assert sys.argv[2] == "summary"
counts = Counter()
for original, a, b in zip(selection, readback("A"), readback("B")):
    _, _, _, prompt, tokens, finish, reuse = original
    counts["requests"] += 1
    counts["prompt_all"] += int(prompt == a["prompt"] == b["prompt"])
    counts["tokens_ab"] += int(a["tokens"] == b["tokens"])
    counts["tokens_all"] += int(tokens == a["tokens"] == b["tokens"])
    counts["finish_all"] += int(finish == a["finish"] == b["finish"])
    counts["cache_changed_from_original"] += int(reuse != a["reused_tokens"] or reuse != b["reused_tokens"])
    counts["cache_changed_ab"] += int(a["reused_tokens"] != b["reused_tokens"])
print(json.dumps(counts, indent=2, sort_keys=True))
assert counts["prompt_all"] == counts["tokens_ab"] == counts["finish_all"] == len(selection)
