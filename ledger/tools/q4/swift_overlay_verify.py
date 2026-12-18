#!/usr/bin/env python3
"""Swift overlay (v3.0.373): checks an overlay file fetched from a mirror against huggingface.co, tensor by tensor, by the
sha256 of three 64 KiB samples (start, middle, end).
usage: swift_overlay_verify.py local <overlay dir> <samples.json>        (where the file is: writes the samples)
       swift_overlay_verify.py remote <samples.json> [<headers cache>]   (where huggingface.co is reachable: compares)"""
import hashlib, json, os, struct, sys, time, urllib.error, urllib.request
B = ("ukisai/Swift-Qwen4-35B-A3B", "b4be5d497ee6c2ac6312aa32f88fdfead364422e")
K = 65536


def picks(L):
    return [0, max(0, L // 2 - K // 2), max(0, L - K)]


def local(d, out):
    p = os.path.join(d, "model.safetensors")
    with open(p, "rb") as h:
        n = struct.unpack("<Q", h.read(8))[0]
        hd = json.loads(h.read(n))
        rows = {}
        for name, e in sorted(hd.items()):
            if name == "__metadata__":
                continue
            s, t = e["data_offsets"]
            r = []
            for o in picks(t - s):
                h.seek(8 + n + s + o)
                r.append(hashlib.sha256(h.read(min(K, t - s - o))).hexdigest()[:16])
            rows[name] = {"len": t - s, "shape": e["shape"], "dtype": e["dtype"], "samples": r}
    json.dump(rows, open(out, "w"))
    print(len(rows), "tensors")
    return 0


def get(url, rng=None, tries=12):
    for t in range(tries):
        try:
            h = {"User-Agent": "astral-lab-verify/1.0"}
            if rng:
                h["Range"] = "bytes=%d-%d" % rng
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=120) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if t == tries - 1:
                raise
            ra = e.headers.get("Retry-After") if e.code == 429 else None
            time.sleep(min(600, int(ra)) if ra and ra.isdigit() else (90 if e.code == 429 else 2 * (t + 1)))
        except Exception:
            if t == tries - 1:
                raise
            time.sleep(2 * (t + 1))


def remote(samples, cache=None):
    rows = json.load(open(samples))
    res = lambda f: "https://huggingface.co/%s/resolve/%s/%s" % (B[0], B[1], f)
    ib = json.loads(get(res("model.safetensors.index.json")))["weight_map"]
    hb = {}
    if cache and os.path.exists(cache):
        hb = json.load(open(cache))[1]
    bad, n = [], 0
    for name, x in sorted(rows.items()):
        f = ib[name]
        if f not in hb:
            m = struct.unpack("<Q", get(res(f), (0, 7)))[0]
            hb[f] = [8 + m, json.loads(get(res(f), (8, 8 + m - 1)))]
        base, e = hb[f][0], hb[f][1][name]
        s, t = e["data_offsets"]
        if t - s != x["len"] or e["shape"] != x["shape"] or e["dtype"] != x["dtype"]:
            bad.append((name, "meta"))
            continue
        got = [hashlib.sha256(get(res(f), (base + s + o, base + s + o + min(K, t - s - o) - 1))).hexdigest()[:16] for o in picks(t - s)]
        n += 1
        if got != x["samples"]:
            bad.append((name, "samples"))
    print(json.dumps({"tensors": len(rows), "checked": n, "differ": bad}))
    return 0 if not bad and n == len(rows) else 2


if __name__ == "__main__":
    a = sys.argv[1:]
    sys.exit(local(*a[1:3]) if a[0] == "local" else remote(*a[1:3]))
