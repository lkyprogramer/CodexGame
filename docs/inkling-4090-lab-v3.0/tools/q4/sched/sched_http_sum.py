"""Q4-25 HTTP gate (v3.0.462): the scheduler's part of a q4_sched_http.sh run fetched to <dir> (http_sum.py prints the rest): the
X3 answer (its subagent read the nonce), the X4 review, each request's x-openai-subagent value and class, and the times requests
gave way. usage: python3 -IB sched_http_sum.py <dir>"""
import collections, json, os, re, sys
b = sys.argv[1]
def rd(f):
    p = os.path.join(b, f)
    return open(p, errors="replace").read() if os.path.exists(p) else ""
recs = [json.loads(l) for l in open(os.path.join(b, "requests.jsonl"))]
sub = {r["request_id"]: r["data"].get("subagent") for r in recs if r["event"] == "request_prompt"}
ends = {r["request_id"]: r["data"] for r in recs if r["event"] == "request_end"}
ylds = [r for r in recs if r["event"] == "request_yield"]
x3 = rd("x3.txt").strip().strip("\x60 \n")
print("%-44s %s" % ("x3 answer is nonce3 (read by its subagent)", "PASS" if x3 and x3 == rd("nonce3.expected").strip() else "FAIL"))
for l in rd("steps.txt").splitlines():
    if re.match(r"(x3|x4|p4) ", l):
        print("  " + l)
rv = rd("x4.txt")
print("x4 review names the skipped first element: %s (%d chars)" % (bool(re.search(r"range\(1|xs\[0\]|first (element|item|value)|index 0|skip", rv, re.I)), len(rv)))
c = collections.Counter((sub.get(i) or "-", e.get("class")) for i, e in ends.items())
print("requests by x-openai-subagent and class:")
for (s, k), n in sorted(c.items()):
    print("  %-22s %-12s %d" % (s, k, n))
print("yields: %d" % len(ylds))
for y in ylds:
    d = y["data"]
    e = ends.get(y["request_id"], {})
    print("  %s class=%s held=%s of %s, after: park=%s reuse=%s reused=%s first_ms=%s" % (y["request_id"][-8:], d.get("class"), d.get("held"), d.get("prompt_tokens"), e.get("park"), e.get("reuse"), e.get("reused_tokens"), e.get("first_ms")))
bg = [e for i, e in ends.items() if e.get("class") == "background"]
if bg:
    print("background requests: %d, prefill ms p50 %.0f, first ms max %.0f" % (len(bg), sorted(e.get("prefill_ms") or 0 for e in bg)[len(bg) // 2], max(e.get("first_ms") or 0 for e in bg)))
