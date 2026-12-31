"""Builds a GGUF that takes everything from the Q8_0 file except the routed experts of the trunk (blk.0-39), which come per layer from another source.
usage: mk.py OUT.gguf SPEC     SPEC: comma list of <source>:<layers>[:gu or :d], layers as 0-39 or 3+7+9, gu only gate and up, d only down; later entries win. sources: g u x (GGUF files) n (NVFP4 safetensors, stored as Q8_0) q (the Q8_0 file)
       mk.py check             the NVFP4 reader against the Q8_0 file, relative error of a few tensors"""
import glob, json, os, struct, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import gg
M = os.path.expanduser("~/inkling-lab-v3/models/qwen4"); D = M + "/qx2"
SRC = {"q": D + "/q8-1.gguf", "u": D + "/ud-iq3s-1.gguf", "x": D + "/gsq-q3kxl-1.gguf", "g": glob.glob(M + "/ista-gsq-rco-gguf@44ffdcf/*IQ3_S-00001*.gguf")[0]}
NV = M + "/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; LUT = np.array([0, .5, 1, 1.5, 2, 3, 4, 6, -0., -.5, -1, -1.5, -2, -3, -4, -6], np.float32)
b = np.arange(256); e, m = (b >> 3) & 15, b & 7
E4M3 = (np.where(b >> 7, -1.0, 1.0) * np.where(e == 0, m / 8 * 2.0**-6, (1 + m / 8) * 2.0 ** (e - 7.0))).astype(np.float32); E4M3[[127, 255]] = np.nan
idx = json.load(open(NV + "/model.safetensors.index.json"))["weight_map"]; heads = {}
def st(name):
    p = NV + "/" + idx[name]
    if p not in heads:
        with open(p, "rb") as f: n = struct.unpack("<Q", f.read(8))[0]; heads[p] = (json.loads(f.read(n)), n + 8, np.memmap(p, np.uint8, "r"))
    h, base, mm = heads[p]; t = h[name]; a, z = t["data_offsets"]; return t["dtype"], t["shape"], np.asarray(mm[base + a:base + z])
def nvfp4(layer, proj):
    out = []
    for x in range(256):
        k = f"model.language_model.layers.{layer}.mlp.experts.{x}.{proj}_proj.weight"
        d, s, w = st(k); assert d == "U8", d; w = w.reshape(s)
        v = np.empty((s[0], s[1] * 2), np.float32); v[:, 0::2] = LUT[w & 15]; v[:, 1::2] = LUT[w >> 4]
        ds, ss, sc = st(k + "_scale")
        sc = E4M3[sc] if ds in ("F8_E4M3", "U8") else np.frombuffer(sc.tobytes(), {"F32": np.float32, "F16": np.float16}[ds]).astype(np.float32)
        d2, _, s2 = st(k + "_scale_2"); s2 = float(np.frombuffer(s2.tobytes(), {"F32": np.float32, "F16": np.float16}[d2])[0])
        out.append((v.reshape(s[0], -1, 16) * sc.reshape(s[0], -1, 1) * s2).reshape(s[0], -1))
    return np.stack(out)
def q8(v):
    y = v.reshape(-1, 32); d = np.abs(y).max(1) / 127; q = np.rint(y * np.divide(1, d, out=np.zeros_like(d), where=d > 0)[:, None]).astype(np.int8)
    r = np.empty((len(y), 34), np.uint8); r[:, :2] = d.astype(np.float16).view(np.uint8).reshape(-1, 2); r[:, 2:] = q.view(np.uint8); return r
def unq8(raw):
    r = np.frombuffer(raw, np.uint8).reshape(-1, 34); return r[:, 2:].view(np.int8).astype(np.float32) * r[:, :2].copy().view(np.float16).astype(np.float32)
def main():
    Q = gg.read(SRC["q"]); fq = open(SRC["q"], "rb")
    if sys.argv[1] == "check":
        for l, p in ((0, "gate"), (17, "up"), (39, "down")):
            d, t, o = Q["T"][f"blk.{l}.ffn_{p}_exps.weight"]; fq.seek(o); a = unq8(fq.read(gg.nbytes(d, t))).reshape(-1); v = nvfp4(l, p); n = v.reshape(-1); z = unq8(q8(v).tobytes()).reshape(-1)
            print(l, p, d, v.shape, "nvfp4 against q8: relative error %.4f; stored as Q8_0 against nvfp4: %.5f" % (np.linalg.norm(a - n) / np.linalg.norm(a), np.linalg.norm(z - n) / np.linalg.norm(n)))
        return
    who = {}
    for s in sys.argv[2].split(","):
        k, r, *pj = s.split(":")
        for l in (range(int(r.split("-")[0]), int(r.split("-")[1]) + 1) if "-" in r else map(int, r.split("+"))):
            for p in {"gu": ("gate", "up"), "d": ("down",), "": ("gate", "up", "down")}[pj[0] if pj else ""]: who[f"blk.{l}.ffn_{p}_exps.weight"] = k
    S = {k: gg.read(SRC[k]) for k in set(who.values()) - {"q", "n"}}; F = {k: open(SRC[k], "rb") for k in S}; plan, off, al = [], 0, Q["al"]; mem = 0
    for n, (d, t, o) in sorted(Q["T"].items(), key=lambda x: x[1][2]):
        k = who.get(n)
        if k in S: d2, t2, o2 = S[k]["T"][n]; assert d2 == d, n; plan.append((n, d, t2, off, k, o2)); t = t2
        else: plan.append((n, d, t, off, "n" if k == "n" else "q", o))
        z = gg.nbytes(d, t)
        if "_exps" in n and int(n.split(".")[1]) < 40: mem += (d[0] * d[1] * d[2] * 9 // 16) if k == "n" else z
        off += (z + al - 1) // al * al
    pos = {p[0]: p for p in plan}
    with open(sys.argv[1] + ".tmp", "wb") as w:
        fq.seek(0); w.write(fq.read(Q["span"][1]))
        for n in Q["T"]: _, d, t, o, *_ = pos[n]; w.write(struct.pack("<Q", len(n)) + n.encode() + struct.pack("<I", len(d)) + struct.pack(f"<{len(d)}Q", *d) + struct.pack("<IQ", t, o))
        w.write(b"\0" * (-w.tell() % al)); base = w.tell()
        for n, d, t, o, k, so in plan:
            assert w.tell() == base + o; z = gg.nbytes(d, t)
            if k == "n": b2 = q8(nvfp4(int(n.split(".")[1]), n.split("ffn_")[1].split("_")[0])).tobytes(); assert len(b2) == z; w.write(b2)
            else:
                f = fq if k == "q" else F[k]; f.seek(so); left = z
                while left: c = f.read(min(left, 1 << 26)); assert c; w.write(c); left -= len(c)
            w.write(b"\0" * (-w.tell() % al))
    os.rename(sys.argv[1] + ".tmp", sys.argv[1]); print(sys.argv[2], "experts in the engine's memory %.3f GiB" % (mem / 2**30))
main()
