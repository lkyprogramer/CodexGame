# v3.0.456 A1 diagnosis: what a captured Codex Responses request is made of (bytes per top-level field, per tool / namespace,
# per input item). usage: capan.py CAPDIR [min_body_bytes]
import glob, json, os, sys
C = sys.argv[1]; MIN = int(sys.argv[2]) if len(sys.argv) > 2 else 0
for b in sorted(glob.glob(os.path.join(C, "*.body"))):
    raw = open(b, "rb").read()
    if len(raw) < MIN: continue
    meta = json.load(open(b[:-5] + ".meta.json"))
    try: r = json.loads(raw)
    except Exception: print("==", os.path.basename(b), "not json", len(raw)); continue
    h = meta["headers"]
    print("==", os.path.basename(b), meta["line"], "bytes", len(raw), "| ua:", h.get("user-agent"), "| originator:", h.get("originator"), "| version:", h.get("version"))
    print(" top:", {k: len(json.dumps(v, ensure_ascii=False).encode()) for k, v in r.items()})
    tools = r.get("tools") or []
    rows, defer = [], 0
    for t in tools:
        sz = len(json.dumps(t, ensure_ascii=False).encode())
        subs = next((v for v in t.values() if isinstance(v, list) and v and isinstance(v[0], dict) and "type" in v[0]), None) if t.get("type") == "namespace" else None
        defer += sum(1 for s in (subs or [t]) if s.get("defer_loading"))
        rows.append(("%s:%s" % (t.get("type"), t.get("name") or t.get("server_label") or "?"), len(subs) if subs else 1, sz))
    rows.sort(key=lambda x: -x[2])
    print(" tools: %d entries, %d functions, defer_loading %d, %d bytes" % (len(tools), sum(x[1] for x in rows), defer, sum(x[2] for x in rows)))
    for name, cnt, sz in rows[:30]: print("   %-58s %4d %8d" % (name[:58], cnt, sz))
    inp = r.get("input")
    if isinstance(inp, list):
        print(" input: %d items, %d bytes" % (len(inp), len(json.dumps(inp, ensure_ascii=False).encode())))
        for i, it in enumerate(inp):
            s = len(json.dumps(it, ensure_ascii=False).encode())
            text = ""
            if isinstance(it.get("content"), list):
                for c in it["content"]:
                    if isinstance(c, dict) and c.get("text"): text = c["text"]; break
            print("   #%-3d %-14s %-10s %8d  %s" % (i, it.get("type"), it.get("role") or "", s, " ".join(text[:60].split())))
    if r.get("instructions"): print(" instructions bytes", len(r["instructions"].encode()))
