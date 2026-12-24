#!/usr/bin/env python3
"""Prompts from public data sets for run.py: the model answers them itself, so only the contexts come from there.

usage: pubset2.py <dir with the downloaded files> <out.jsonl> [--n 3400] [--max-tokens 1000] [--hold 150]
swesmith (tool calls), sweagent and otagent (agents in text), wildchat (chats of many languages), zh (COIG-CQIA). Each conversation is cut before
a random assistant turn. Held-out items share neither a conversation nor, for the agents, a repository or task with the others.
"""
import argparse, json, random, re
import pyarrow.parquet as pq

a = argparse.ArgumentParser()
a.add_argument("dir"), a.add_argument("out")
a.add_argument("--n", type=int, default=3400), a.add_argument("--max-tokens", type=int, default=1000), a.add_argument("--hold", type=int, default=150)
a = a.parse_args()
rnd = random.Random(20261224)
obj = lambda p, r: {"type": "object", "properties": p, "required": r}
S = {"type": "string"}
TOOLS = [
    {"type": "function", "function": {"name": "bash", "description": "Execute a bash command in the terminal.", "parameters": obj({"command": S}, ["command"])}},
    {"type": "function", "function": {"name": "str_replace_editor", "description": "View, create and edit files.", "parameters": obj({"command": {"type": "string", "enum": ["view", "create", "str_replace", "insert", "undo_edit"]}, "path": S, "file_text": S, "old_str": S, "new_str": S, "insert_line": {"type": "integer"}, "view_range": {"type": "array", "items": {"type": "integer"}}}, ["command", "path"])}},
    {"type": "function", "function": {"name": "submit", "description": "Submit the current state of the repository.", "parameters": obj({}, [])}},
]


def text(c):
    return c if isinstance(c, str) else "".join(x.get("text", "") for x in c or [])


def rows(f, cols, cap):
    p = pq.ParquetFile(f"{a.dir}/{f}")
    n = 0
    for g in rnd.sample(range(p.metadata.num_row_groups), p.metadata.num_row_groups):
        for r in rnd.sample(t := p.read_row_group(g, cols).to_pylist(), len(t)):
            yield r
            n += 1
            if n >= cap:
                return


def cut(m, lim):
    """The messages before a random assistant turn, the context below lim characters."""
    at = [i for i, x in enumerate(m) if x["role"] == "assistant" and i > 0 and sum(len(text(y.get("content"))) for y in m[:i]) < lim]
    return m[: rnd.choice(at)] if at else None


def swesmith():
    seen = set()
    for r in rows("swesmith.parquet", ["messages", "instance_id"], 3013):
        if r["instance_id"] in seen:
            continue
        seen.add(r["instance_id"])
        out = []
        for x in json.loads(r["messages"]):
            c = text(x.get("content"))
            if x["role"] == "assistant":
                t = [{"id": k["id"], "type": "function", "function": {"name": k["function"]["name"], "arguments": k["function"]["arguments"]}} for k in x.get("tool_calls") or []]
                out.append({"role": "assistant", "content": c} | ({"tool_calls": t} if t else {}))
            elif x["role"] == "tool":
                out.append({"role": "tool", "content": c, "tool_call_id": (x.get("tool_call_ids") or ["0"])[0]})
            else:
                out.append({"role": x["role"], "content": c})
        yield r["instance_id"].split(".")[0], out, 170000, TOOLS


def sweagent():
    seen = set()
    for r in rows("sweagent.parquet", ["instance_id", "trajectory"], 6670):
        if r["instance_id"] in seen:
            continue
        seen.add(r["instance_id"])
        role = {"ai": "assistant"}
        yield r["instance_id"].rsplit("-", 1)[0], [{"role": role.get(x["role"], x["role"]), "content": x.get("text") or x.get("system_prompt") or ""} for x in r["trajectory"]], 170000, None


def otagent():
    seen = set()
    for r in rows("otagent.parquet", ["conversations", "task"], 15209):
        if r["task"] in seen:
            continue
        seen.add(r["task"])
        yield "ot" + r["task"], [{"role": x["role"], "content": x["content"]} for x in r["conversations"]], 170000, None


def wildchat():
    for r in rows("wildchat.parquet", ["conversation", "language", "toxic", "conversation_hash"], 59857):
        p = {"Chinese": 1.0, "English": 0.3}.get(r["language"], 0.12)
        if not r["toxic"] and rnd.random() < p:
            yield r["conversation_hash"], [{"role": x["role"], "content": x["content"]} for x in r["conversation"]], 40000, None


def zh():
    v = [json.loads(l) for l in open(a.dir + "/zh.jsonl")]
    rnd.shuffle(v)
    for i, r in enumerate(v):
        yield f"zh{i}", [{"role": "user", "content": r["instruction"] + ("\n" + r["input"] if r.get("input") else "")}, {"role": "assistant", "content": ""}], 20000, None


share = {swesmith: 0.27, sweagent: 0.12, otagent: 0.16, wildchat: 0.33, zh: 0.12}
items = []
for f, p in share.items():
    n = 0
    for grp, m, lim, tools in f():
        m = cut([x for x in m if x.get("content") or x.get("tool_calls") or x["role"] == "assistant"], lim)
        if not m or m[-1]["role"] not in ("user", "tool") or not text(m[-1].get("content")).strip():
            continue
        b = {"model": "openclaw/Qwen4-35B-A3B", "messages": m, "temperature": 1, "top_k": 20, "top_p": 0.95, "max_completion_tokens": a.max_tokens, "reasoning_effort": rnd.choices(["off", "low", "high", "xhigh"], [0.45, 0.2, 0.15, 0.2])[0]}
        items.append((f.__name__, grp, b | ({"tools": tools} if tools else {})))
        n += 1
        if n >= a.n * p:
            break
    print(f.__name__, n)
rnd.shuffle(items)
hold, per = set(), {}
for k, g, _ in items:  # whole groups, an even number of each source
    if per.get(k, 0) < a.hold // len(share) and (k, g) not in hold:
        hold.add((k, g))
        per[k] = per.get(k, 0) + sum(1 for x in items if x[:2] == (k, g))
items.sort(key=lambda x: (x[0], x[1]) not in hold)
with open(a.out, "w") as f:
    for i, (k, g, b) in enumerate(items):
        f.write(json.dumps({"hold": (k, g) in hold, "s": i, "src": k, "path": "/v1/chat/completions", "body": b}, ensure_ascii=False) + "\n")
print("requests", len(items), "held out", sum((k, g) in hold for k, g, _ in items), per)
