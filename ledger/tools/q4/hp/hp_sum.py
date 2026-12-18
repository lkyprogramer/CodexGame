"""Q4-24 (v3.0.460): summaries of a q4_hp_gate.sh run fetched to <dir> (phase dirs with requests.jsonl, <driver>.json,
host_mem.txt, mem_snap.txt). Prints G1 (equality with ref, content sha256), G2 (client TTFT by class, cold prefills, host peak),
G3 (old vs new binary) and press (host table reads, storage reads, page cache residency). usage: python3 -IB hp_sum.py <dir>"""
import hashlib, json, os, sys
b = sys.argv[1]
def has(ph):
    return os.path.exists(os.path.join(b, ph, "requests.jsonl"))
def ends(ph):
    return [json.loads(l)["data"] for l in open(os.path.join(b, ph, "requests.jsonl")) if '"request_end"' in l]
def drv(ph):
    for f in os.listdir(os.path.join(b, ph)):
        if f.endswith(".json") and f != "pin.json":
            return json.load(open(os.path.join(b, ph, f)))
def pct(v, p):
    v = sorted(v)
    return v[min(len(v) - 1, int(round(p / 100 * (len(v) - 1))))] if v else None
def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()[:12]
def cls(d):
    p = d.get("park") or ""
    if p in ("switched", "unparked"):
        return "L1"
    if p in ("switched-host", "unparked-host"):
        return "L2"
    if d.get("reuse") == "cold" and d.get("prompt_tokens", 0) >= 8192:
        return "cold"
    return "same"
if has("ref"):
    ref = {r["name"]: r["content"] for r in drv("ref")}
    for ph in ("test", "test2"):
        if not has(ph):
            continue
        rows = list(zip(drv(ph), ends(ph)))
        same = sum(1 for r, _ in rows if ref.get(r["name"]) == r["content"])
        print("G1 %s: %d/%d answers equal to ref" % (ph, same, len(rows)))
        for r, d in rows:
            print("  %-4s %-14s %-8s ref=%s same=%s park_ms=%.1f split_ms=%s host=%s" % (r["name"], d.get("park") or "-", d.get("reuse"), sha(ref.get(r["name"], "")), ref.get(r["name"]) == r["content"], d.get("park_ms") or 0, d.get("park_split_ms"), d.get("host_parked")))
for ph in ("g2lazy", "g2ahead", "g2off", "g2base", "g2"):
    if not has(ph):
        continue
    rows = list(zip(drv(ph), ends(ph)))
    print("G2 %s:" % ph)
    for who in ("M", "S"):
        for c in ("L1", "L2", "cold", "same"):
            v = [r["first_s"] * 1e3 for r, d in rows if r["name"][0] == who and r["name"] != "M0" and cls(d) == c]
            if v:
                print("  %s %-4s n=%2d ttft_ms p50=%.0f p95=%.0f max=%.0f" % (who, c, len(v), pct(v, 50), pct(v, 95), max(v)))
    mv = [r["first_s"] * 1e3 for r, d in rows if r["name"][0] == "M" and r["name"] != "M0"]
    print("  M all n=%d ttft_ms p50=%.0f p95=%.0f; server prefill_ms p50=%.1f; decode tok/s p50=%.0f" % (len(mv), pct(mv, 50), pct(mv, 95), pct([d["prefill_ms"] for r, d in rows if r["name"][0] == "M" and r["name"] != "M0"], 50), pct([len(r["content"]) and (r["usage"]["completion_tokens"] / d["decode_ms"] * 1e3) for r, d in rows if r["name"][0] == "M" and r["name"] != "M0" and d.get("decode_ms")], 50)))
    sp = [d.get("park_split_ms") for r, d in rows if d.get("park_split_ms")]
    if sp:
        print("  demotion ms p50/max=%.0f/%.0f (n>0: %d); host restore ms p50/max=%.0f/%.0f (n>0: %d)" % (pct([x[0] for x in sp if x[0] > 0] or [0], 50), max(x[0] for x in sp), sum(1 for x in sp if x[0] > 0), pct([x[1] for x in sp if x[1] > 0] or [0], 50), max(x[1] for x in sp), sum(1 for x in sp if x[1] > 0)))
    cold = sum(1 for r, d in rows if d.get("reuse") == "cold" and d.get("prompt_tokens", 0) >= 8192)
    first = sum(1 for r, d in rows if r["name"] == "M0" or (r["name"][0] == "S" and r["name"].endswith(".1")))
    hp = [d.get("host_parked") or [0, 0, 0] for d in ends(ph)]
    hm = [l.split() for l in open(os.path.join(b, ph, "host_mem.txt")) if len(l.split()) == 3]
    print("  cold prefills >=8K: %d (first requests of the 7 conversations: %d); host tier peak used/taken MiB %d/%d; server RSS max %.1f GiB; MemAvailable min %.1f GiB" % (cold, first, max(x[1] for x in hp) >> 20, max(x[2] for x in hp) >> 20, max(int(x[1]) for x in hm) / 2**20, min(int(x[2]) for x in hm) / 2**20))
if has("g3new") and has("g3old"):
    for (x, dx), (y, dy) in zip(zip(drv("g3new"), ends("g3new")), zip(drv("g3old"), ends("g3old"))):
        ca, cb = x["usage"]["completion_tokens"], y["usage"]["completion_tokens"]
        print("G3 %s tokens %d/%d same=%s ttft_ms %.1f/%.1f prefill_ms %.1f/%.1f decode tok/s %.1f/%.1f (new/old)" % (x["name"], ca, cb, x["content"] == y["content"], x["first_s"] * 1e3, y["first_s"] * 1e3, dx["prefill_ms"], dy["prefill_ms"], ca / dx["decode_ms"] * 1e3, cb / dy["decode_ms"] * 1e3))
for ph in ("pressctl", "press", "press201"):
    if not has(ph):
        continue
    rows = list(zip(drv(ph), ends(ph)))
    print("press %s:" % ph)
    fill = [d for r, d in rows if r["name"].startswith("F")]
    print("  fill: %d requests, host tier peak used/taken MiB %d/%d, demotions %d, dropped %d, cold >=8K %d" % (len(fill), max((d.get("host_parked") or [0, 0, 0])[1] for d in fill) >> 20, max((d.get("host_parked") or [0, 0, 0])[2] for d in fill) >> 20, sum((d.get("park_moves") or [0, 0])[0] for d in fill), sum((d.get("park_moves") or [0, 0])[1] for d in fill), sum(1 for d in fill if d.get("reuse") == "cold")))
    hr = [d.get("host_rows") or [0, 0, 0] for r, d in rows]
    io = [d.get("io_read_bytes") or 0 for r, d in rows]
    print("  all requests: host table read ms per request p50=%.1f p95=%.1f p99=%.1f max-call=%.2f; storage read MiB total %.1f (max per request %.1f)" % (pct([x[1] for x in hr], 50), pct([x[1] for x in hr], 95), pct([x[1] for x in hr], 99), max(x[2] for x in hr), sum(io) / 2**20, max(io) / 2**20))
    for r, d in rows:
        if r["name"][0] in "NR":
            ct = r["usage"]["completion_tokens"]
            print("  %s prompt %d park=%s ttft_ms %.0f prefill_ms %.0f (%.1f us/token) decode tok/s %.0f host rows %s storage read MiB %.1f" % (r["name"], d["prompt_tokens"], d.get("park") or "-", r["first_s"] * 1e3, d["prefill_ms"], d["prefill_ms"] * 1e3 / max(1, d["prompt_tokens"] - (d.get("reused_tokens") or 0)), ct / d["decode_ms"] * 1e3 if d.get("decode_ms") else 0, [round(x, 2) for x in (d.get("host_rows") or [])], (d.get("io_read_bytes") or 0) / 2**20))
    snap = os.path.join(b, ph, "mem_snap.txt")
    if os.path.exists(snap):
        cur = None
        for l in open(snap):
            p = l.split()
            if l.startswith("=="):
                cur = p[1]
                res = 0
            elif len(p) == 3 and p[0].isdigit():
                res += int(p[0])
            elif l.startswith("gguf_res"):
                print("  %s: GGUF resident %.2f GiB" % (cur, int(p[1]) / 2**30))
            elif l.startswith("some"):
                print("  %s: safetensors resident %.2f GiB; memory pressure %s" % (cur, res / 2**30, " ".join(p[1:4])))
            elif l.startswith("MemAvailable") or l.startswith("MemFree") or l.startswith("Shmem") or l.startswith("read_bytes"):
                print("  %s: %s %s" % (cur, p[0], p[1]))
