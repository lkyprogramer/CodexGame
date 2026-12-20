"""Tool errors and malformed calls of the saved pi sessions. usage: toolerr.py <out dir>   prints counts and short heads"""
import collections, glob, json, os, re, sys
out = sys.argv[1]; E = collections.defaultdict(collections.Counter); X = collections.defaultdict(list); N = collections.Counter(); S = collections.defaultdict(collections.Counter)
for f in glob.glob(out + "/*/*/sessions/**/*.jsonl", recursive=True):
    arm, name = os.path.relpath(f, out).split("/")[:2]
    if arm not in ("qwen", "glimmer"): continue
    call = {}
    for l in open(f):
        m = (json.loads(l).get("message") or {})
        if m.get("role") == "assistant":
            S[arm][m.get("stopReason")] += 1
            if m.get("errorMessage"): X[arm, "API"].append((name, m["errorMessage"][:160]))
            txt = "".join(c.get("text") or "" for c in m["content"] if c.get("type") == "text")
            if re.search(r"<tool_call|<function|<\|tool|call:|</think|<\|channel", txt): X[arm, "LEAK"].append((name, re.search(r".{0,60}(<tool_call|<function|<\|tool|call:|</think|<\|channel).{0,80}", txt, re.S)[0].replace("\n", " ")))
            for c in m["content"]:
                if c.get("type") == "toolCall": call[c["id"]] = c; N[arm, c["name"]] += 1
        elif m.get("role") == "toolResult" and m.get("isError"):
            t = " ".join(c.get("text", "") for c in m["content"]); n = m.get("toolName")
            k = n + ": " + ("exit code" if n == "bash" and "exited with code" in t else "timeout" if "timed out" in t else re.sub(r"[/\w.-]*/[\w./-]+", "<p>", t)[:70].replace("\n", " ")); E[arm][k] += 1; X[arm, k].append((name, t[:150].replace("\n", " ")))
for a in ("qwen", "glimmer"):
    print("==", a, "calls", {k[1]: v for k, v in N.items() if k[0] == a}, "stop", dict(S[a]))
    for k, v in E[a].most_common(25): print("  %4d %s" % (v, k))
    for k in ("API", "LEAK"):
        for x in X[a, k][:12]: print("   ", k, x)
