"""Compute diagnostics on the complete A tier, without changing the frozen 55-task score."""
import json,sys
from pathlib import Path

arms = {}
for arm in ["A1","B1","B2","A2"]:
    part = list(map(json.loads, (Path(sys.argv[1]+"_"+arm)/"merged.jsonl").open()))
    assert len({r['task'] for r in part}) == len(part) == 24
    assert all(r['task'].startswith('a-') and r["rep"] == int(arm[-1]) for r in part)
    arms[arm]=part
assert len({tuple(sorted(r["task"] for r in part)) for part in arms.values()})==1
for arm in [*arms,"A","B"]:
    part = [r for k in arms if k.startswith(arm) for r in arms[k]]
    def total(k):
        return sum(r[k] or 0 for r in part)
    ok=total("ok")
    print(arm,"n",len(part),"pass",ok,"timed_out",total('timeout'),"unanswered",sum(not r['requests'] for r in part))
    print("per solve", *(f"{k}={total(k)/ok:.4f}" for k in ["wall_s","model_s","tool_s","out","out_think","in_new","requests"]))
    print("aggregate model milliseconds per output token, including prompt processing",round(total("model_s")*1000/total("out"),4))
    print("not solved", sorted(r["task"] for r in part if not r["ok"]))
