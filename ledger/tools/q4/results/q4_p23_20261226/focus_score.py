"""Summarize every attempt in the post-selection live control."""
import json, sys
from pathlib import Path
scores = dict()
for name in ("A1", "B1", "B2", "A2"):
    d = Path(sys.argv[1]+"_focus_"+name)
    rows = list(map(json.loads, (d/"merged.jsonl").open()))
    assert len(rows) == 8 and all(r["requests"] for r in rows)
    scores[name] = rows
    print(name, "solved", sum(x["ok"] for x in rows), "timeouts", sum(x["timeout"] for x in rows))
tasks = sorted({x["task"] for x in scores["A1"]})
for arm in "AB":
    rows = scores[arm+"1"] + scores[arm+"2"]
    assert len(tasks)==4
    print(arm, "total",len(rows), "solved",sum(x["ok"] for x in rows), "timeout", sum(x["timeout"] for x in rows))
    for task in tasks:
        xs = sorted((x for x in rows if x["task"]==task),key=lambda x:x["rep"])
        assert [x["rep"] for x in xs]==[1,2,3,4]
        print(task, "pass", "".join(str(int(x["ok"])) for x in xs), "timeouts",sum(x["timeout"] for x in xs), "requests",sum(x["requests"] for x in xs),"model_s",round(sum(x["model_s"] for x in xs),2))
