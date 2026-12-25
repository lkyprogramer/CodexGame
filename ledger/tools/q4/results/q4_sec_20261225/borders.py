#!/usr/bin/env python3
"""How many tool calls of captured requests the border check would refuse. Prints counts only."""
import glob, io, json, os, re, subprocess, sys
sys.path.insert(0, os.path.expanduser("~/inkling-lab-v3/scratch/v2"))
import capture_gw as cg

root = os.path.expanduser("~/capture")
NEXT = re.compile(r"</parameter>[ \t\n\r\f]*<parameter=([^>]*)>\r?\n([^\n]*)")

OPEN = re.compile(r"(?:^|\n)<parameter=([^>\n]*)>\r?\n")

def before(t, at):
    """The key of the block of this text that ends there, or None."""
    s = t[max(t.rfind("</parameter>", 0, at), 0):at]
    o = [m[1] for m in OPEN.finditer(s)]
    return o[0] if o else None

def text(c):
    if isinstance(c, str): return [c]
    return [p.get("text") or "" for p in c or [] if isinstance(p, dict)] if isinstance(c, list) else []

def borders(texts):
    return {(m[1], m[2].rstrip(), before(t, m.start())) for t in texts for m in NEXT.finditer(t)}

def rows():
    for f in sorted(glob.glob(root + "/requests-*")):
        data = subprocess.run(["zstd", "-dc", f], capture_output=True, check=True).stdout if f.endswith(".zst") else open(f, "rb").read()
        yield from (json.loads(l) for l in io.BytesIO(data) if l.strip())

blobs = cg.load_blobs(root)
import collections
kinds = collections.Counter()
seen, n = set(), dict(requests=0, calls=0, several=0, refused=0, with_borders=0)
for r in rows():
    try: b = cg.restore(r, blobs)
    except Exception: continue
    if isinstance(b, (bytes, str)): b = json.loads(b)
    n["requests"] += 1
    given = set()
    props = {}
    for t in b.get("tools") or []:
        f = t.get("function") or t
        props[f.get("name")] = (f.get("parameters") or {}).get("properties")
    for m in b.get("messages") or b.get("input") or []:
        if not isinstance(m, dict): continue
        calls = []
        if m.get("type") == "function_call": calls = [m]
        elif m.get("role") == "assistant": calls = [c.get("function") or {} for c in m.get("tool_calls") or []]
        else: given |= borders(text(m.get("content")) + text(m.get("output")))
        for c in calls:
            key = (c.get("name"), str(c.get("arguments")))
            if key in seen: continue
            seen.add(key); n["calls"] += 1
            try: a = json.loads(c.get("arguments") or "")
            except Exception: continue
            if not isinstance(a, dict) or len(a) < 2: continue
            n["several"] += 1
            first = lambda v: (v if isinstance(v, str) else json.dumps(v)).split("\n")[0].rstrip()
            it = list(a.items())
            short = {(k, v) for k, v, _ in given}
            hit = [i for i in range(1, len(it)) if (it[i][0], first(it[i][1])) in short]
            n["refused"] += bool(hit)
            ok = lambda o: o is not None and (props.get(c.get("name")) is None or o in props[c.get("name")])
            h2 = [i for i in hit if any(k == it[i][0] and v == first(it[i][1]) and not ok(o) for k, v, o in given)]
            n["not_quoted"] = n.get("not_quoted", 0) + bool(h2)
            for i in hit: kinds[(c.get("name"), it[i][0], len(first(it[i][1])), i in h2)] += 1
    n["with_borders"] += bool(given)
print(json.dumps(n))
for k, v in kinds.most_common(12): print(v, k)
