#!/usr/bin/env python3
"""Swift overlay (v3.0.373): the 130 attention projections that differ between Swift-Qwen4-35B-A3B and Qwen4-35B-A3B
(swift_bf16_diff summary), fetched by HTTP Range from the Swift repo into one safetensors file for ASTRAL_Q4_OVERLAY.
Also checks that the local release checkpoint (the deployment's dense source) holds the official values of these tensors:
three 64 KiB samples of each, official repo vs local bytes.
SRC_A / SRC_B ("<endpoint>|<revision>", default https://huggingface.co and the pinned revisions) name where the official and
the Swift repos are read, e.g. hf-mirror or ModelScope ("https://www.modelscope.cn/models|master") where huggingface.co is
unreachable; such bytes are checked afterwards against huggingface.co by sampled hashes (swift_overlay_verify.py).
usage: swift_overlay_fetch.py <summary.json> <local checkpoint dir> <out dir>"""
import hashlib, json, os, struct, sys, time, urllib.error, urllib.request
A = ("Qwen/Qwen4-35B-A3B", "c93e56b88723044caa5fb44d752795e41f7a0cc8")
B = ("ukisai/Swift-Qwen4-35B-A3B", "b4be5d497ee6c2ac6312aa32f88fdfead364422e")
UA = {"User-Agent": "astral-lab-overlay/1.0"}
CH = 64 << 20


def get(url, rng=None, tries=12):
    for t in range(tries):
        try:
            h = dict(UA)
            if rng:
                h["Range"] = "bytes=%d-%d" % rng
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=300) as r:
                b = r.read()
            if rng and len(b) != rng[1] - rng[0] + 1:
                raise IOError("short read %d of %d" % (len(b), rng[1] - rng[0] + 1))
            return b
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
    src = os.environ.get("SRC_A" if repo is A else "SRC_B")
    end, rev = src.split("|", 1) if src else ("https://huggingface.co", repo[1])
    return "%s/%s/resolve/%s/%s" % (end.rstrip("/"), repo[0], rev, f)


def header(repo, f):
    n = struct.unpack("<Q", get(res(repo, f), (0, 7)))[0]
    return 8 + n, json.loads(get(res(repo, f), (8, 8 + n - 1)))


def local_header(path):
    with open(path, "rb") as h:
        n = struct.unpack("<Q", h.read(8))[0]
        return 8 + n, json.loads(h.read(n))


def main(summary, local, out):
    names = json.load(open(summary))["changed"]
    ib = json.loads(get(res(B, "model.safetensors.index.json")))["weight_map"]
    ia = json.loads(get(res(A, "model.safetensors.index.json")))["weight_map"]
    il = json.load(open(os.path.join(local, "model.safetensors.index.json")))["weight_map"]
    hb = {f: header(B, f) for f in sorted({ib[n] for n in names})}
    ha = {f: header(A, f) for f in sorted({ia[n] for n in names})}
    hl = {f: local_header(os.path.join(local, f)) for f in sorted({il[n] for n in names})}
    meta, off = {}, 0
    for n in sorted(names):
        e = hb[ib[n]][1][n]
        ln = e["data_offsets"][1] - e["data_offsets"][0]
        meta[n] = {"dtype": e["dtype"], "shape": e["shape"], "data_offsets": [off, off + ln]}
        off += ln
    hj = json.dumps(meta, separators=(",", ":")).encode()
    hj += b" " * (-(8 + len(hj)) % 8)
    os.makedirs(out, exist_ok=True)
    tmp = os.path.join(out, "model.safetensors.part")
    base_eq, base_bad = 0, []
    with open(tmp, "wb") as w:
        w.write(struct.pack("<Q", len(hj)) + hj)
        d0 = 8 + len(hj)
        for i, n in enumerate(sorted(names)):
            fb = ib[n]
            bb, e = hb[fb][0], hb[fb][1][n]
            s, t = e["data_offsets"]
            w.seek(d0 + meta[n]["data_offsets"][0])
            p = s
            while p < t:
                q = min(t, p + CH)
                w.write(get(res(B, fb), (bb + p, bb + q - 1)))
                p = q
            # the local checkpoint's copy against the official repo (three 64 KiB samples)
            ea, el = ha[ia[n]][1][n], hl[il[n]][1][n]
            if ea["dtype"] != el["dtype"] or ea["shape"] != el["shape"] or ea["shape"] != e["shape"]:
                base_bad.append((n, "meta"))
                continue
            sa, ta = ea["data_offsets"]
            sl = el["data_offsets"][0]
            L, k = ta - sa, 65536
            ok = True
            with open(os.path.join(local, il[n]), "rb") as h:
                for r in (0, max(0, L // 2 - k // 2), max(0, L - k)):
                    m = min(k, L - r)
                    h.seek(hl[il[n]][0] + sl + r)
                    if h.read(m) != get(res(A, ia[n]), (ha[ia[n]][0] + sa + r, ha[ia[n]][0] + sa + r + m - 1)):
                        ok = False
            base_eq += ok
            if not ok:
                base_bad.append((n, "samples"))
            print("%d/%d %s" % (i + 1, len(names), n), flush=True)
    os.replace(tmp, os.path.join(out, "model.safetensors"))
    hs = hashlib.sha256()
    with open(os.path.join(out, "model.safetensors"), "rb") as h:
        for b in iter(lambda: h.read(CH), b""):
            hs.update(b)
    rec = {"swift": B, "official": A, "src_a": os.environ.get("SRC_A"), "src_b": os.environ.get("SRC_B"), "tensors": len(names), "bytes": off, "sha256": hs.hexdigest(), "local_equals_official_samples": base_eq, "local_differs": base_bad}
    json.dump(rec, open(os.path.join(out, "MANIFEST.json"), "w"), indent=1)
    print(json.dumps(rec))
    return 0 if not base_bad else 2


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
