#!/usr/bin/env python3
"""Task bench, step 1: one record per attempt, merged from the runner, the pi session and the capture gateway. CPU only.
usage: tb_merge.py <run dir> <gateway dir> <tokenizer.json> <out.jsonl> [--arm qwen]
  <run dir>: runs.jsonl, grades.jsonl, <arm>/<task>.<think>.r<rep>/sessions, <arm>/serve.*/capture (the layout of glimmer/g3/g3.py).
Times are unions of intervals on the wall clock, so parallel tools and requests count once:
  model_s   requests at the gateway; tool_s  tool runs outside of them; start_s  before the first request; end_s  after the last event;
  gap_s     the rest (the agent between two events). The five add up to wall_s.
  ttft and decode: a request's time to its first streamed part, and the remainder, divided over thinking, text and tool arguments by tokens.
No prompt, answer or tool text is written."""
import collections, glob, json, os, sys
from tokenizers import Tokenizer

out, gwdir, tokp, dst = sys.argv[1:5]
ARM = sys.argv[sys.argv.index("--arm") + 1] if "--arm" in sys.argv else "qwen"
sys.path.insert(0, gwdir)
import capture_gw as gw  # noqa: E402
tok = Tokenizer.from_file(tokp)


def n(s):
    return len(tok.encode(s, add_special_tokens=False).ids) if s else 0


def rows(f):
    return [json.loads(l) for l in open(os.path.join(out, f)) if l.strip()]


def union(iv):
    r = []
    for a, b in sorted(x for x in iv if x[1] > x[0]):
        if r and a <= r[-1][1]:
            r[-1][1] = max(r[-1][1], b)
        else:
            r.append([a, b])
    return r


def size(iv):
    return sum(b - a for a, b in union(iv))


key = lambda r: (r["arm"], r["task"], r["think"], r["rep"])
ok = {key(r): r["ok"] for r in rows("grades.jsonl")}
runs = {key(r): r for r in rows("runs.jsonl")}
cap = sorted((x for d in glob.glob("%s/%s/serve.*/capture" % (out, ARM)) for x in gw.records(d) if "times" in x), key=lambda x: x["ts"])
recs = []
for k, r in sorted(runs.items(), key=lambda z: z[1]["t0"]):
    if k[0] != ARM or ok.get(k) is None:
        continue
    t0, t1 = r["t0"], r["t1"]
    c = collections.Counter()
    tools, last, seen, edit, pend = [], t0, collections.Counter(), None, {}
    for p in sorted(glob.glob("%s/%s/%s.%s.r%s/sessions/**/*.jsonl" % ((out,) + k), recursive=True)):
        for l in open(p):
            m = json.loads(l).get("message") or {}
            if m.get("role") == "assistant":
                u = m.get("usage") or {}
                c["turns"] += 1
                c["in_new"] += u.get("input", 0)
                c["in_cached"] += u.get("cacheRead", 0)
                c["out"] += u.get("output", 0)
                c["peak_ctx"] = max(c["peak_ctx"], u.get("totalTokens", 0))
                c["truncated"] += m.get("stopReason") == "length"
                for x in m.get("content") or []:
                    if x.get("type") == "thinking":
                        c["out_think"] += n(x.get("thinking"))
                    elif x.get("type") == "text":
                        c["out_text"] += n(x.get("text"))
                    elif x.get("type") == "toolCall":
                        a = json.dumps(x.get("arguments"), ensure_ascii=False, sort_keys=True)
                        c["out_args"] += n(a)
                        c["tool_calls"] += 1
                        seen[x.get("name"), a] += 1
                        pend[x.get("id")] = m["timestamp"] / 1000 + (m.get("durationMs") or 0) / 1000
            elif m.get("role") == "toolResult":
                e = m["timestamp"] / 1000
                pend.pop(m.get("toolCallId"), None)
                tools.append((e - (m.get("durationMs") or 0) / 1000, e))
                last = max(last, e)
                c["tool_errors"] += bool(m.get("isError"))
                c["tool_result_tokens"] += sum(n(x.get("text")) for x in m.get("content") or [] if x.get("type") == "text")
                if edit is None and m.get("toolName") in ("edit", "write") and not m.get("isError"):
                    edit = e - t0
    c["repeat_calls"] = sum(v - 1 for v in seen.values())
    xs = [x for x in cap if t0 <= x["ts"] <= t1]
    mod, s = [], collections.Counter()
    first = None
    for x in xs:
        t = x["times"]
        e = min(x["ts"] + t["end"], t1)
        mod.append((x["ts"], e))
        last = max(last, e)
        marks = [v for v in (t.get("first_reasoning"), t.get("first_text")) if v is not None]
        f = min(marks) if marks else (t.get("first_byte") or 0)
        f = min(f, e - x["ts"])
        if first is None:
            first = f
        rp = x.get("reply") or {}
        w = [n(rp.get("reasoning")), n(rp.get("content")) if isinstance(rp.get("content"), str) else 0, n(json.dumps(rp["tool_calls"], ensure_ascii=False)) if rp.get("tool_calls") else 0]
        d = e - x["ts"] - f
        s["ttft_sum_s"] += f
        for name, v in zip(("decode_think_s", "decode_text_s", "decode_args_s"), w):
            s[name] += d * v / sum(w) if sum(w) else 0
    if pend and r["timeout"]:  # stopped while a tool ran: it has no result
        tools.append((min(pend.values()), t1))
        last = t1
    start = (xs[0]["ts"] - t0) if xs else 0
    allv = size(mod + [(max(a, t0), min(b, t1)) for a, b in tools])
    model = size(mod)
    end = max(t1 - last, 0)
    recs.append({"schema": 1, "arm": k[0], "task": k[1], "think_level": k[2], "rep": k[3], "ok": bool(ok[k]), "timeout": r["timeout"],
                 "wall_s": round(t1 - t0, 3), "model_s": round(model, 3), "tool_s": round(allv - model, 3), "start_s": round(start, 3), "end_s": round(end, 3),
                 "gap_s": round(t1 - t0 - allv - start - end, 3), "requests": len(xs), "ttft_first_s": round(first or 0, 3), "first_edit_s": edit and round(edit, 3),
                 **{q: round(s[q], 3) for q in ("ttft_sum_s", "decode_think_s", "decode_text_s", "decode_args_s")},
                 **{q: c[q] for q in ("turns", "in_new", "in_cached", "peak_ctx", "out", "out_think", "out_text", "out_args", "tool_calls", "tool_errors", "repeat_calls", "tool_result_tokens", "truncated")}})
with open(dst, "w") as f:
    f.writelines(json.dumps(r) + "\n" for r in recs)
allrecs = recs
for lev in sorted({r["think_level"] for r in allrecs}):
  recs = [r for r in allrecs if r["think_level"] == lev]
  N, S = len(recs), lambda q: sum(r[q] for r in recs)
  won = sum(r["ok"] for r in recs) or float("nan")
  print(lev, "attempts %d, solved %d, expected wall per solved task %.1f s, expected model time %.1f s" % (N, won, S("wall_s") / won, S("model_s") / won))
  for q in ("wall_s", "model_s", "tool_s", "start_s", "end_s", "gap_s", "ttft_sum_s", "decode_think_s", "decode_text_s", "decode_args_s", "requests", "turns", "in_new", "in_cached", "out", "out_think", "out_text", "out_args", "tool_errors", "repeat_calls"):
      print("  %-16s mean %10.1f  share of wall %5.1f%%" % (q, S(q) / N, 100 * S(q) / S("wall_s")) if q.endswith("_s") else "  %-16s mean %10.1f" % (q, S(q) / N))
  print("  per solved task: output %.0f, thinking %.0f; attempts with |gap| > 5%% of wall: %d; without requests: %d" % (S("out") / won, S("out_think") / won, sum(abs(r["gap_s"]) > .05 * r["wall_s"] for r in recs), sum(not r["requests"] for r in recs)))
