#!/usr/bin/env python3
"""Swift-Qwen4 BF16 tensor diff against the official Qwen4 BF16 (v3.0.358, audit section 4): which tensors changed.
For each tensor of the official index: shard LFS sha256 equal in both repos (same shard name) -> equal; else compare the
safetensors header entry (dtype, shape, byte length) and the sha256 of three 64 KiB samples (start, middle, end of the
tensor's bytes) read with HTTP Range. Equal samples say "likely unchanged", unequal ones prove a change.
usage: swift_bf16_diff.py <out.json>"""
import concurrent.futures as cf, hashlib, json, os, struct, sys, time, urllib.error, urllib.request
A = ("Qwen/Qwen4-35B-A3B", "c93e56b88723044caa5fb44d752795e41f7a0cc8")
B = ("ukisai/Swift-Qwen4-35B-A3B", "b4be5d497ee6c2ac6312aa32f88fdfead364422e")
UA = {"User-Agent": "astral-lab-diff/1.0"}
def get(url, rng=None, tries=12):
    for t in range(tries):
        try:
            h = dict(UA)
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
def res(repo, f):
    return "https://huggingface.co/%s/resolve/%s/%s" % (repo[0], repo[1], f)
def tree(repo):
    j = json.loads(get("https://huggingface.co/api/models/%s/tree/%s?recursive=1" % repo))
    return {x["path"]: (x.get("lfs") or {}).get("oid") for x in j if x.get("type") == "file"}
def header(repo, f):
    n = struct.unpack("<Q", get(res(repo, f), (0, 7)))[0]
    return 8 + n, json.loads(get(res(repo, f), (8, 8 + n - 1)))
def samples(repo, f, base, off):
    s, e = off
    L, k = e - s, 65536
    picks = [s, s + max(0, L // 2 - k // 2), max(s, e - k)]
    return [hashlib.sha256(get(res(repo, f), (base + p, base + min(p + k, e) - 1))).hexdigest()[:16] for p in picks]
def main(out):
    ia = json.loads(get(res(A, "model.safetensors.index.json")))["weight_map"]
    ib = json.loads(get(res(B, "model.safetensors.index.json")))["weight_map"]
    ta, tb = tree(A), tree(B)
    shards = sorted(set(ia.values()) | set(ib.values()))
    hc = out + ".headers.json"
    if os.path.exists(hc):
        ha, hb = json.load(open(hc))
    else:
        ha = {f: header(A, f) for f in sorted(set(ia.values()))}
        hb = {f: header(B, f) for f in sorted(set(ib.values()))}
        json.dump([ha, hb], open(hc, "w"))
    part = out + ".part.jsonl"
    done = {}
    if os.path.exists(part):
        for l in open(part):
            n, r = json.loads(l)
            done[n] = r
    rows, todo = {}, []
    for name in sorted(set(ia) | set(ib)):
        if name not in ia or name not in ib:
            rows[name] = {"status": "only_" + ("official" if name in ia else "swift")}
            continue
        fa, fb = ia[name], ib[name]
        ea, eb = ha[fa][1][name], hb[fb][1][name]
        meta_eq = ea["dtype"] == eb["dtype"] and ea["shape"] == eb["shape"] and (ea["data_offsets"][1] - ea["data_offsets"][0]) == (eb["data_offsets"][1] - eb["data_offsets"][0])
        if not meta_eq:
            rows[name] = {"status": "meta_differs", "a": ea, "b": eb}
        elif fa == fb and ta.get(fa) and ta.get(fa) == tb.get(fb):
            rows[name] = {"status": "equal_shard", "shard": fa}
        else:
            if name in done:
                rows[name] = done[name]
            else:
                todo.append((name, fa, fb, ea, eb))
    def job(t):
        name, fa, fb, ea, eb = t
        sa = samples(A, fa, ha[fa][0], ea["data_offsets"])
        sb = samples(B, fb, hb[fb][0], eb["data_offsets"])
        return name, {"status": "samples_equal" if sa == sb else "changed", "shape": ea["shape"], "dtype": ea["dtype"], "shard_a": fa, "shard_b": fb, "a": sa, "b": sb}
    pf = open(part, "a")
    with cf.ThreadPoolExecutor(3) as ex:
        for i, (name, r) in enumerate(ex.map(job, todo)):
            rows[name] = r
            pf.write(json.dumps([name, r]) + "\n"); pf.flush()
            if i % 100 == 0:
                print("sampled", i, "of", len(todo), flush=True)
    summ = {}
    for r in rows.values():
        summ[r["status"]] = summ.get(r["status"], 0) + 1
    changed = sorted(n for n, r in rows.items() if r["status"] in ("changed", "meta_differs"))
    json.dump({"official": A, "swift": B, "summary": summ, "equal_shards": sorted(f for f in shards if ta.get(f) and ta.get(f) == tb.get(f)),
               "changed": changed, "rows": rows}, open(out, "w"), indent=1)
    print(json.dumps(summ))
if __name__ == "__main__":
    main(sys.argv[1])
