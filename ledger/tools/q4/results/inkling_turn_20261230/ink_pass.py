#!/usr/bin/env python3
"""One tool-task pass of Inkling, per task, without any text. usage: ink_pass.py <run dir> > out.jsonl
prompt_tokens and out_tokens come from the agent's sessions, request_s from the engine's access log (by time of day of the task), repeat_max is the
most a prefix reuse could save: for each request the smaller of its own and the previous request's prompt of the same session."""
import datetime, glob, json, os, sys
run = sys.argv[1]; J = lambda f: [json.loads(l) for l in open(f) if l.strip()]
ok = {(g["task"], g["rep"]): g["ok"] for g in J(run + "/grades.jsonl")}
log = []
for l in open(run + "/server.log", errors="replace"):
    if '"event":"http_request"' in l and "/v1/chat/completions" in l:
        d = json.loads(l); t = datetime.datetime.fromisoformat(d["timestamp"].replace("Z", "+00:00")).timestamp(); log.append((t, d["duration_ms"] / 1000))
tot = {}
for r in J(run + "/runs.jsonl"):
    x = {"task": r["task"], "rep": r["rep"], "ok": ok[r["task"], r["rep"]], "timeout": r["timeout"], "wall_s": r["wall"], "requests": 0, "prompt_tokens": 0, "repeat_max": 0, "out_tokens": 0}
    for f in glob.glob(f'{run}/{r["arm"]}/{r["task"]}.{r["think"]}.r{r["rep"]}/sessions/**/*.jsonl', recursive=True):
        before = 0
        for l in open(f, errors="replace"):
            if '"usage"' not in l: continue
            u = (json.loads(l).get("message") or {}).get("usage")
            if not u or not u.get("input"): continue
            x["requests"] += 1; x["prompt_tokens"] += u["input"] + u["cacheRead"]; x["out_tokens"] += u["output"]; x["repeat_max"] += min(before, u["input"] + u["cacheRead"]); before = u["input"] + u["cacheRead"]
    x["request_s"] = round(sum(d for t, d in log if r["t0"] <= t <= r["t1"] + 1), 1); print(json.dumps(x))
    for k, v in x.items():
        if isinstance(v, (int, float)) and k != "rep": tot[k] = round(tot.get(k, 0) + v, 1)
tot["wall_per_solved_s"] = round(tot["wall_s"] / tot["ok"], 1); tot["request_s_per_solved"] = round(tot["request_s"] / tot["ok"], 1); print(json.dumps({"total": tot}))
