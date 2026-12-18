"""Q4-26 (v3.0.463): summary of a q4_pool_gate.sh run fetched to <dir>. G1 (hp test against ref), the shared prefix check (A and
B answers equal: a start from the pool answers as a miss), A against off (the anchor split's numerics), the new conversations'
TTFT with and without the pool, and per request the pool fields of the request log. usage: python3 -IB pool_sum.py <dir>"""
import hashlib, json, os, sys
b = sys.argv[1]
def has(ph):
    return os.path.exists(os.path.join(b, ph, "requests.jsonl"))
def drv(ph):
    for f in sorted(os.listdir(os.path.join(b, ph))):
        if f.endswith(".json"):
            return {r["name"]: r for r in json.load(open(os.path.join(b, ph, f)))}
def ends(ph):
    return {json.loads(l)["request_id"]: json.loads(l)["data"] for l in open(os.path.join(b, ph, "requests.jsonl")) if '"request_end"' in l}
ok = True
if has("ref") and has("test"):
    ref, t = drv("ref"), drv("test")
    same = sum(1 for n, r in t.items() if ref.get(n, {}).get("content") == r["content"])
    print("G1 test (pool on): %d/%d answers equal to ref" % (same, len(t)))
    ok &= same == len(t) == len(ref)
def show(ph):
    rows, e = drv(ph) or {}, ends(ph)
    for n, r in rows.items():
        d = e.get(r["id"], {})
        print("  %-3s %-6s prompt %6s anchors %-14s park %-14s reuse %-8s reused %6s pool %-6s pool_ms %6.1f restore_ms %6.1f prefill %6.0f ms ttft %.3f s sha %s" % (
            ph, n, d.get("prompt_tokens"), ",".join(str(x) for x in d.get("anchors") or []) or "-", d.get("park") or "-", d.get("reuse"), d.get("reused_tokens"), d.get("pool") or "-", d.get("pool_ms") or 0,
            (d.get("park_split_ms") or [0, 0])[1], d.get("prefill_ms") or 0, r["first_s"] if r["first_s"] is not None else -1, hashlib.sha256(r["content"].encode()).hexdigest()[:12]))
    return rows
for ph in ("off", "A", "B", "bigoff", "big"):
    if has(ph):
        print(ph + ":")
        show(ph)
if has("A") and has("B"):
    a, bb = drv("A"), drv("B")
    same = sum(1 for n in a if bb.get(n, {}).get("content") == a[n]["content"])
    print("hit = miss: A and B %d/%d answers equal" % (same, len(a)))
    ok &= same == len(a)
if has("A") and has("off"):
    a, off = drv("A"), drv("off")
    same = sum(1 for n in a if off.get(n, {}).get("content") == a[n]["content"])
    print("A against off (the split at the anchor; informational): %d/%d answers equal" % (same, len(a)))
    for n in ("N2", "N3", "N4"):
        if n in off and n in a:
            print("  %s ttft: off %.3f s, pool %.3f s" % (n, off[n]["first_s"], a[n]["first_s"]))
if has("big") and has("bigoff"):
    g, go = drv("big"), drv("bigoff")
    print("big M2 ttft: off %.3f s, pool %.3f s; M1 wall %.2f / %.2f s (miss: plus the store)" % (go["M2"]["first_s"], g["M2"]["first_s"], go["M1"]["wall_s"], g["M1"]["wall_s"]))
    same = sum(1 for n in g if go.get(n, {}).get("content") == g[n]["content"])
    print("big against bigoff (the split at the anchor; informational): %d/%d answers equal" % (same, len(g)))
    ok &= g["M2"]["first_s"] < go["M2"]["first_s"] / 4
print("RESULT", "PASS" if ok else "FAIL")
