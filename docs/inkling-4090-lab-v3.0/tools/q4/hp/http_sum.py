"""Q4-24 HTTP gate (v3.0.461): summary of a q4_hp_http.sh run fetched to <dir>: answers and checks, then per step the requests in the
lab server log (park source, reuse, prefill, first token, decode), the resumes, cold prefills and host memory.
usage: python3 -IB http_sum.py <dir>"""
import json, os, re, sys
b = sys.argv[1]
def rd(f):
    p = os.path.join(b, f)
    return open(p, errors="replace").read() if os.path.exists(p) else ""
ends = [json.loads(l)["data"] for l in open(os.path.join(b, "requests.jsonl")) if '"request_end"' in l]
steps = []
for l in rd("steps.txt").splitlines():
    m = re.match(r"(\S+) rc=(\d+) wall=([\d.]+) requests=(\d*)\.\.(\d*)$", l)
    if m:
        steps.append((m.group(1), int(m.group(2)), float(m.group(3)), int(m.group(4) or 0), int(m.group(5) or 0)))
    else:
        print(l)
nonce, code = rd("nonce.expected").strip(), rd("code.expected").strip()
def ans(n):
    return rd(n + ".txt").strip().strip("\x60 \n")
# v3.0.463: the lines that raise IncompleteRead in code (b5.code; older runs: b5.expected, which also has two comment lines).
exp = (rd("b5.code") or rd("b5.expected")).split()
checks = [("x1_1 answer is the nonce", ans("x1_1") == nonce), ("x1_2 answer is the nonce reversed", ans("x1_2") == nonce[::-1]),
          ("x1_3 answer is its first 6 characters", ans("x1_3") == nonce[:6]), ("x2_1 answer has the vault code", bool(code) and code in ans("x2_1")),
          ("x2_2 answer has the vault code", bool(code) and code in ans("x2_2")),
          ("p3 names IncompleteRead lines %s" % ",".join(exp), bool(exp) and all(re.search(r"\b%s\b" % e, rd("out_p3.txt")) for e in exp)),
          ("check_b.py prints ok", rd("chk_b.txt").strip().endswith("ok"))]
for n, ok in checks:
    print("%-44s %s" % (n, "PASS" if ok else "FAIL"))
print("all steps rc=0:", all(s[1] == 0 for s in steps))
def cls(d):
    p = d.get("park") or ""
    if p in ("pool", "switched-pool"):
        return "pool"
    if p in ("switched", "unparked"):
        return "L1"
    if p in ("switched-host", "unparked-host"):
        return "L2"
    if d.get("reuse") == "cold":
        return "cold"
    return "same"
first = {}
for name, rc, wall, a, z in steps:
    print("%s rc=%d wall=%.1f s requests %d..%d" % (name, rc, wall, a, z))
    for i in range(a, min(z, len(ends))):
        d = ends[i]
        gen = len(d.get("tokens") or [])
        dec = gen / d["decode_ms"] * 1e3 if d.get("decode_ms") else 0
        print("  #%-3d %-4s prompt %6d reused %6s %-6s park %-13s park_ms %6.1f split %-14s prefill %7.0f ms first %7.0f ms gen %4d %5.0f tok/s host_parked %s host_rows %s io %s pool %s" % (
            i, cls(d), d.get("prompt_tokens", 0), d.get("reused_tokens"), d.get("reuse"), d.get("park") or "-", d.get("park_ms") or 0,
            d.get("park_split_ms"), d.get("prefill_ms") or 0, d.get("first_ms") or 0, gen, dec, d.get("host_parked"), d.get("host_rows"), d.get("io_read_bytes"), d.get("pool") or "-"))
        first.setdefault(name, (i, d))
print("resumes (first request of each continued step):")
for n in ("p2", "x1_2", "x2_2", "p3", "x1_3", "p4"):
    if n in first:
        i, d = first[n]
        print("  %-5s #%-3d %-4s prompt %6d reused %6s first %6.0f ms park_ms %.1f" % (n, i, cls(d), d.get("prompt_tokens", 0), d.get("reused_tokens"), d.get("first_ms") or 0, d.get("park_ms") or 0))
cold = [(i, d) for i, d in enumerate(ends) if cls(d) == "cold" and d.get("prompt_tokens", 0) >= 8192]
print("cold prefills of 8K tokens or more: %d (%s)" % (len(cold), ", ".join("#%d %d tok %.0f ms" % (i, d["prompt_tokens"], d.get("prefill_ms") or 0) for i, d in cold)))
rows = [l.split() for l in rd("host_mem.txt").splitlines() if len(l.split()) == 4]
if rows:
    print("server RSS peak %.2f GiB; MemFree min %.2f GiB; MemAvailable min %.2f GiB" % (max(int(r[1]) for r in rows) / 2**20, min(int(r[2]) for r in rows) / 2**20, min(int(r[3]) for r in rows) / 2**20))
hp = [d.get("host_parked") for d in ends if d.get("host_parked") is not None]
print("requests %d, host_parked max %s" % (len(ends), max(hp) if hp else None))
